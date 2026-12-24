"""Affinité avec le parent emprunté là où elle sert : fiche de run, dossier de CM, recherche de parents.

Aucun appel réseau n'est permis dans ces trois lectures (faux transport vide) ; données factices.
"""

from __future__ import annotations

import json
import os
from unittest import mock

from paddock.brief import brief
from paddock.brief import tools as brief_tools  # noqa: F401  (déclare cm_brief)
from paddock.calc import borrowed
from paddock.core import db
from paddock.core.toolkit import TOOLS, ToolContext, ToolError
from paddock.umamoe import client as umamoe_client
from paddock.umamoe import lender
from paddock.umamoe import tools as umamoe_tools
from paddock.watch.http import Response
from tests.test_prep_support import PrepTestCase, account_export, custom_veteran
from tests.test_roster_support import LENDER_A, ancestor
from tests.test_watch_versions import FakeTransport

KEY = "cle-factice-0123456789"


class RunSheetAffinityTest(PrepTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.transport = FakeTransport()
        patcher = mock.patch.object(lender, "TRANSPORT", self.transport)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_run_parents_carry_affinity_source_and_missing(self) -> None:
        ids = self.build_tree()
        build, parent_run = self.get(ids["prep"])["candidates"][0]["runs"]
        block = build["parents"]["affinity"]
        self.assertTrue(block["available"])
        self.assertTrue(block["exact"])
        self.assertEqual(block["borrowed_source"]["source"], "roster")
        self.assertEqual(block["status"], "verified_in_game")
        self.assertEqual(block["missing"], [])
        self.assertIsNone(parent_run["parents"]["affinity"])
        self.assertEqual(self.transport.requests, [])

    def test_unknown_lender_says_what_is_missing(self) -> None:
        ids = self.build_tree()
        run = self.get(f"run:{ids['run']}")["item"]
        self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": run["revision"], "changes": {
            "parents": {"owned": {"veteran_id": 5002},
                        "borrowed": {"lender_id": "618204773951", "card_id": 900201}}}})
        run = self.get(f"run:{ids['run']}")["item"]
        self.assertEqual(run["parents"]["borrowed"]["card_id"], 900201)
        block = run["parents"]["affinity"]
        self.assertFalse(block["available"])
        self.assertTrue(block["missing"])
        self.assertEqual(self.transport.requests, [])
        # Le message est lu par le joueur sur la fiche de run : ni nom de paramètre, ni nom interne de source.
        for text in block["missing"]:
            for word in ("borrowed", "declared", "card_id", "roster :", "umamoe", "grandparents"):
                self.assertNotIn(word, text)
        self.assertIn("lignée", block["missing"][0].lower())
        self.assertIn("borrowed.declared", block["detail"])     # le détail technique reste lisible par Claude

    def test_lender_with_several_parents_is_said_in_plain_words(self) -> None:
        lineage = [ancestor(10, 900101), ancestor(20, 900101, owner=LENDER_A)]
        self.import_roster(account_export([custom_veteran(5002, card_id=900201), custom_veteran(5003),
                                           custom_veteran(5001, succession_chara_array=lineage),
                                           custom_veteran(5004, succession_chara_array=[
                                               ancestor(10, 900101), ancestor(20, 900201, owner=LENDER_A)])]))
        with db.transaction(self.db_path, write=False) as conn:
            block = borrowed.trio(conn, self.account_id, 900101, 5002, {"lender_id": str(LENDER_A), "card_id": None})
        self.assertFalse(block["available"])
        self.assertNotIn("card_id", block["missing"][0])
        self.assertIn("plusieurs parents", block["missing"][0].lower())
        self.assertIn("card_id", block["detail"])

    def run_with(self, borrowed_fields: dict, owned: int = 5002) -> dict:
        self.run_id = self.build_tree()["run"]
        self.tool("prep_update", {"node": "run", "id": self.run_id, "base_revision": 1, "changes": {
            "parents": {"owned": {"veteran_id": owned}, "borrowed": borrowed_fields}}})
        return self.get(f"run:{self.run_id}")["item"]

    def test_affinity_follows_the_lender_really_used(self) -> None:
        unknown = {"lender_id": "618204773951", "lender_name": "Premier factice", "card_id": 900201}
        known = {"lender_id": str(LENDER_A), "lender_name": "Second factice"}
        block = self.run_with({**unknown, "alternates": [known], "chosen_lender_id": str(LENDER_A)})[
            "parents"]["affinity"]
        self.assertTrue(block["available"])
        self.assertEqual(block["lender"], {"lender_id": str(LENDER_A), "name": "Second factice", "role": "alternate",
                                           "label": "Second factice (remplaçant utilisé)"})
        # Dossier du CM : même prêteur, et le choix est renvoyé.
        item = self.tool("cm_brief", {"cm_id": 22, "sections": ["affinities"]})["affinities"]["items"][0]
        self.assertEqual(item["borrowed"]["chosen_lender_id"], str(LENDER_A))
        self.assertEqual(item["affinity"], block)

    def test_unknown_alternate_is_said_and_never_shows_the_main_affinity(self) -> None:
        run = self.run_with({"lender_id": str(LENDER_A), "alternates": [
            {"lender_id": "618204773951", "lender_name": "Second factice", "affinity": 151}],
            "chosen_lender_id": "618204773951"})
        block = run["parents"]["affinity"]
        self.assertFalse(block["available"])
        self.assertNotIn("value", block)
        self.assertIn("Second factice (remplaçant utilisé)", block["missing"][0])
        self.assertEqual(self.transport.requests, [])

    def test_main_lender_is_named_when_nobody_was_chosen(self) -> None:
        block = self.run_with({"lender_id": str(LENDER_A)})["parents"]["affinity"]
        self.assertTrue(block["available"])
        self.assertEqual((block["lender"]["role"], block["lender"]["label"]), ("main", "prêteur principal"))

    def assert_for_the_player(self, block: dict) -> None:
        self.assertFalse(block["available"])
        for word in ("parent1_id", "parent_id", "card_id", "borrowed"):
            self.assertNotIn(word, " ".join(block["missing"]))
        self.assertIn("parent possédé", block["missing"][0])
        self.assertIn("parent1_id", block["detail"])

    def test_owned_parent_from_a_capture_or_gone_is_said_in_plain_words(self) -> None:
        run = self.run_with({"lender_id": str(LENDER_A)})
        self.assertTrue(run["parents"]["affinity"]["available"])
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE roster_veterans SET source = 'capture' WHERE trained_chara_id = 5002")
        self.assert_for_the_player(self.get(f"run:{self.run_id}")["item"]["parents"]["affinity"])
        with db.transaction(self.db_path, write=False) as conn:
            self.assert_for_the_player(borrowed.trio(conn, self.account_id, 900101, 99999,
                                                     {"lender_id": str(LENDER_A), "card_id": None}))

    def lender_record(self, card_id: int = 900201, **fields) -> None:
        record = {"lender_id": "618204773951", "outcome": "ok", "card_id": card_id, "left_card_id": None,
                  "right_card_id": None, "wins": {}, "message": "", "route": umamoe_client.PROFILE_ROUTE,
                  "http_status": 200, "fetched_at": "2026-12-19T05:00:00Z", "trainer_name": "Prêteur factice",
                  "parent_rank": 18294, **fields}
        lender._store(self.db_path, self.account_id, record)

    def borrowed_of_run(self, card_id: int | None = 900201) -> dict:
        self.run_id = self.build_tree()["run"]
        run = self.get(f"run:{self.run_id}")["item"]
        lent = {"lender_id": "618204773951", **({"card_id": card_id} if card_id else {})}
        self.tool("prep_update", {"node": "run", "id": self.run_id, "base_revision": run["revision"], "changes": {
            "parents": {"owned": {"veteran_id": 5002}, "borrowed": lent}}})
        return self.get(f"run:{self.run_id}")["item"]["parents"]["borrowed"]

    def test_run_sheet_shows_lender_name_and_parent_score_from_the_kept_reading(self) -> None:
        self.lender_record()
        lent = self.borrowed_of_run()
        self.assertEqual(lent["lender"], {
            "name": "Prêteur factice", "parent_rank": 18294, "source": "umamoe", "source_label": lender.SOURCE_LABEL,
            "status": "guide", "status_label": lent["lender"]["status_label"], "date": "2026-12-19T05:00:00Z"})
        self.assertTrue(lent["lender"]["status_label"])
        self.assertEqual(self.transport.requests, [])   # lecture de la fiche : jamais d'appel

    def test_run_sheet_lender_block_absent_without_usable_reading(self) -> None:
        self.assertIsNone(self.borrowed_of_run()["lender"])                     # aucun relevé gardé
        self.lender_record(card_id=900101)                                      # le prêteur partage une autre carte
        run = self.get(f"run:{self.run_id}")["item"]
        self.assertIsNone(run["parents"]["borrowed"]["lender"])
        self.lender_record(trainer_name=None, parent_rank=None)                 # relevé d'avant la migration 020
        run = self.get(f"run:{self.run_id}")["item"]
        self.assertIsNone(run["parents"]["borrowed"]["lender"])
        self.lender_record(outcome="unavailable", card_id=None)                 # relevé inexploitable
        run = self.get(f"run:{self.run_id}")["item"]
        self.assertIsNone(run["parents"]["borrowed"]["lender"])
        self.assertEqual(self.transport.requests, [])

    def test_lender_block_read_back_is_ignored_on_write(self) -> None:
        """Relire une run puis renvoyer parents tel quel ne doit pas échouer ; lender n'est jamais stocké."""
        self.lender_record()
        lent = self.borrowed_of_run()
        run = self.get(f"run:{self.run_id}")["item"]
        forged = {**lent, "lender": {"name": "Faux nom", "parent_rank": 1}}
        self.tool("prep_update", {"node": "run", "id": self.run_id, "base_revision": run["revision"], "changes": {
            "parents": {"owned": {"veteran_id": 5002}, "borrowed": forged}}})
        with db.transaction(self.db_path, write=False) as conn:
            stored = conn.execute("SELECT parents_json FROM prep_runs WHERE id = ?", (self.run_id,)).fetchone()[0]
        self.assertNotIn("lender\"", stored.replace("lender_id", ""))
        again = self.get(f"run:{self.run_id}")["item"]["parents"]["borrowed"]
        self.assertEqual(again["lender"]["name"], "Prêteur factice")

    def test_run_sheet_lender_block_is_per_account(self) -> None:
        self.lender_record()
        lender._store(self.db_path, self.other_id, {
            "lender_id": "618204773951", "outcome": "ok", "card_id": 900201, "left_card_id": None,
            "right_card_id": None, "wins": {}, "message": "", "route": umamoe_client.PROFILE_ROUTE,
            "http_status": 200, "fetched_at": "2026-12-01T05:00:00Z", "trainer_name": "Autre compte",
            "parent_rank": 1})
        self.assertEqual(self.borrowed_of_run()["lender"]["name"], "Prêteur factice")

    def test_borrowed_card_id_validated(self) -> None:
        ids = self.build_tree()
        run = self.get(f"run:{ids['run']}")["item"]
        with self.assertRaisesRegex(ToolError, "card_id"):
            self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": run["revision"],
                                      "changes": {"parents": {"borrowed": {"lender_id": "1", "card_id": "x"}}}})

    def test_brief_affinities_for_the_cm_preparations(self) -> None:
        ids = self.build_tree()
        out = self.tool("cm_brief", {"cm_id": 22, "sections": ["affinities"]})
        section = out["affinities"]
        self.assertEqual(section["total"], 1)
        item = section["items"][0]
        self.assertEqual((item["preparation_id"], item["candidate_id"], item["run_id"]),
                         (ids["prep"], ids["candidate"], ids["run"]))
        self.assertEqual(item["owned_veteran_id"], 5002)
        self.assertEqual(item["borrowed"]["lender_id"], str(LENDER_A))
        self.assertTrue(item["affinity"]["available"])
        free = self.tool("cm_brief", {"target": {"surface": "turf", "distance": 2000}, "sections": ["affinities"]})
        self.assertEqual(free["affinities"]["total"], 0)
        self.assertEqual(self.tool("cm_brief", {"cm_id": 22, "sections": ["affinities"]}, self.other_id)
                         ["affinities"]["total"], 0)
        self.assertIn("affinities", brief.PAGES)
        self.assertEqual(self.transport.requests, [])


def search_answer() -> Response:
    inheritance = {"inheritance_id": 1, "account_id": "618204773951", "main_parent_id": 900201,
                   "parent_left_id": 900101, "parent_right_id": 0, "parent_rank": 1, "parent_rarity": 3,
                   "blue_sparks": [], "pink_sparks": [], "green_sparks": [], "white_sparks": [], "win_count": 1,
                   "white_count": 0, "main_blue_factors": 0, "main_pink_factors": 0, "main_green_factors": 0,
                   "main_white_factors": [], "main_white_count": 0, "affinity_score": None,
                   "main_win_saddles": [1], "left_win_saddles": [], "right_win_saddles": []}
    broken = {**inheritance, "main_parent_id": "x"}
    items = [{"account_id": "618204773951", "trainer_name": "P", "inheritance": inheritance},
             {"account_id": "618204773952", "trainer_name": "Q", "inheritance": broken}]
    return Response(200, {}, json.dumps({"items": items, "total": "2", "page": 0, "limit": 10,
                                         "total_pages": 1}).encode())


class ParentSearchAffinityTest(PrepTestCase):
    def call(self, args: dict, transport) -> dict:
        umamoe_client.QUOTA.reset()
        self.addCleanup(umamoe_client.QUOTA.reset)
        with mock.patch.dict(os.environ, {"PADDOCK_UMAMOE_API_KEY": KEY}), \
                mock.patch.object(umamoe_tools, "TRANSPORT", transport):
            with db.transaction(self.db_path, write=False) as conn:
                return TOOLS["parent_search"].handler(ToolContext(conn, self.account_id, db_path=self.db_path), args)

    def test_affinity_per_result_without_extra_call(self) -> None:
        transport = FakeTransport(search_answer())
        out = self.call({"main_parent_id": [900201], "affinity_with": {"trainee_card_id": 900101,
                                                                       "parent_id": 5002}}, transport)
        self.assertEqual(len(transport.requests), 1)
        self.assertNotIn("affinity_with", transport.requests[0]["url"])
        first, second = out["items"]
        self.assertEqual(first["inheritance"]["main_win_saddles"], [1])
        block = first["affinity"]
        self.assertTrue(block["available"])
        self.assertFalse(block["exact"])   # victoires des grands-parents inconnues (listes vides)
        self.assertEqual(block["borrowed_source"]["source"], "umamoe")
        self.assertFalse(second["affinity"]["available"])
        self.assertTrue(out["affinity_note"])

    def test_affinity_with_validated_before_any_call(self) -> None:
        transport = FakeTransport()
        with self.assertRaisesRegex(ToolError, "parent_id"):
            self.call({"affinity_with": {"trainee_card_id": 900101, "parent_id": 999}}, transport)
        self.assertEqual(transport.requests, [])
