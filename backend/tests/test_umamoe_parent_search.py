"""parent_search : filtres d'étincelles validés avant tout appel, réponse décodée par le référentiel, relevé de lignée
du prêteur gardé pour la fiche de run et calc affinity.

Faux transport (aucun appel réseau), mini master.mdb factice, identifiants de joueur inventés. Les valeurs
d'étincelles suivent le codage lu dans le code public de uma.moe : identifiant de base du facteur (identifiant
du référentiel sans son chiffre d'étoiles) × 10 + étoiles.
"""

from __future__ import annotations

import json
import os
from unittest import mock

from paddock.app import load_domains
from paddock.core import db, guide
from paddock.core.toolkit import TOOLS, ToolContext, ToolError
from paddock.umamoe import client as umamoe_client
from paddock.umamoe import factors
from paddock.umamoe import lender
from paddock.umamoe import tools as umamoe_tools
from paddock.watch.http import Response
from tests.test_prep_support import PrepTestCase
from tests.test_watch_versions import FakeTransport

KEY = "cle-factice-0123456789"
LENDER = "618204773951"          # identifiants de joueur inventés
OTHER_LENDER = "618204773952"


def inheritance(**changes) -> dict:
    base = {"inheritance_id": 1, "account_id": LENDER, "main_parent_id": 900201, "parent_left_id": 900101,
            "parent_right_id": 0, "parent_rank": 18294, "parent_rarity": 3,
            "blue_sparks": [109], "pink_sparks": [3305], "green_sparks": [], "white_sparks": [7777771],
            "win_count": 1, "white_count": 1, "main_blue_factors": 103, "main_pink_factors": 3303,
            "main_green_factors": 0, "main_white_factors": [7777771], "main_white_count": 1,
            "affinity_score": None, "main_win_saddles": [1], "left_win_saddles": [], "right_win_saddles": []}
    base.update(changes)
    return base


def search_answer(*items: dict) -> Response:
    items = items or ({"account_id": LENDER, "trainer_name": "Prêteur factice", "inheritance": inheritance()},)
    return Response(200, {}, json.dumps({"items": list(items), "total": "over 10000", "page": 0, "limit": 10,
                                         "total_pages": 1}).encode())


class SearchTestBase(PrepTestCase):
    def setUp(self) -> None:
        super().setUp()
        umamoe_client.QUOTA.reset()
        self.addCleanup(umamoe_client.QUOTA.reset)

    def search(self, args: dict, transport, account_id: int | None = None) -> dict:
        with mock.patch.dict(os.environ, {"PADDOCK_UMAMOE_API_KEY": KEY}), \
                mock.patch.object(umamoe_tools, "TRANSPORT", transport):
            with db.transaction(self.db_path, write=False) as conn:
                ctx = ToolContext(conn, account_id or self.account_id, db_path=self.db_path)
                return TOOLS["parent_search"].handler(ctx, args)


class SparkFilterValidationTest(SearchTestBase):
    def refused(self, args: dict, pattern: str) -> None:
        transport = FakeTransport()
        with self.assertRaisesRegex(ToolError, pattern):
            self.search(args, transport)
        self.assertEqual(transport.requests, [])   # aucun appel plafonné dépensé

    def test_text_instead_of_identifier_is_refused_with_the_format(self) -> None:
        self.refused({"main_parent_pink_sparks": ["Medium 3"]}, "famille factor")
        self.refused({"pink_sparks": ["3303a"]}, "chiffres")
        self.refused({"blue_sparks": ["101,"]}, "chiffres")
        self.refused({"blue_sparks": [True]}, "chiffres")

    def test_star_digit_checked_against_the_field(self) -> None:
        self.refused({"main_parent_pink_sparks": ["3305"]}, "1 à 3")      # facteur propre : 3 étoiles au plus
        self.refused({"main_parent_pink_sparks": ["3300"]}, "1 à 3")      # identifiant de base sans étoiles
        self.refused({"pink_sparks": ["3300"]}, "1 à 9")
        self.refused({"main_parent_blue_sparks": ["4"]}, "1 à 3")         # joker d'étoiles du parent : 1 à 3
        self.refused({"white_sparks": ["3"]}, "joker")                    # joker refusé pour les blanches
        self.refused({"optional_white_sparks": ["7777771"]}, "identifiant de base")

    def test_valid_filters_reach_the_service_unchanged(self) -> None:
        transport = FakeTransport(search_answer())
        self.search({"main_parent_pink_sparks": ["3303"], "blue_sparks": ["101,102", "3"],
                     "optional_white_sparks": ["777770"], "main_white_factors": [7777771]}, transport)
        url = transport.requests[0]["url"]
        for part in ("main_parent_pink_sparks=3303", "blue_sparks=101%2C102", "blue_sparks=3",
                     "optional_white_sparks=777770", "main_white_factors=7777771"):
            self.assertIn(part, url)

    def test_schema_documents_the_format(self) -> None:
        schema = TOOLS["parent_search"].input_schema["properties"]
        for name in ("pink_sparks", "main_parent_pink_sparks", "optional_white_sparks", "main_parent_id",
                     "sort_by", "search_type", "parent_rank"):
            self.assertTrue(schema[name].get("description"), name)
        self.assertIn("factor", schema["main_parent_pink_sparks"]["description"])
        self.assertIn("3303", TOOLS["parent_search"].description)


class DecodedAnswerTest(SearchTestBase):
    def test_sparks_and_cards_named_from_the_reference(self) -> None:
        out = self.search({"main_parent_id": [900201]}, FakeTransport(search_answer()))
        item = out["items"][0]
        self.assertEqual(item["inheritance"]["pink_sparks"], [3305])          # valeurs brutes gardées
        self.assertEqual(out["total"], "over 10000")
        self.assertTrue(out["reference"]["available"])
        cards = item["cards"]
        self.assertEqual(cards["main"]["card_id"], 900201)
        self.assertEqual(cards["main"]["name"], "[Iron Test] Beta Comet")
        self.assertEqual(cards["left"]["chara_name"], "Alpha Runner")
        self.assertIsNone(cards["right"])                                     # 0 : pas de parent
        sparks = item["sparks"]
        own = {(s["color"], s["value"]): s for s in sparks["own"]}
        self.assertEqual(own[("pink", 3303)]["name"], "Medium")
        self.assertEqual(own[("pink", 3303)]["stars"], 3)
        self.assertEqual(own[("blue", 103)]["name"], "Speed")
        self.assertNotIn(("green", 0), own)                                   # 0 : aucun facteur
        lineage = {(s["color"], s["value"]): s for s in sparks["lineage"]}
        self.assertEqual(lineage[("blue", 109)]["stars"], 9)
        self.assertEqual(lineage[("blue", 109)]["name"], "Speed")
        self.assertEqual(lineage[("pink", 3305)]["name"], "Medium")
        unknown = lineage[("white", 7777771)]
        self.assertIsNone(unknown["name"])
        self.assertIn("référentiel", unknown["unknown"])
        self.assertTrue(out["sparks_note"])

    def test_unknown_card_is_said_not_guessed(self) -> None:
        answer = search_answer({"account_id": LENDER, "trainer_name": "P",
                                "inheritance": inheritance(main_parent_id=999999)})
        item = self.search({}, FakeTransport(answer))["items"][0]
        self.assertIsNone(item["cards"]["main"]["name"])
        self.assertIn("référentiel", item["cards"]["main"]["unknown"])

    def test_grandparent_factors_decoded_when_the_service_sends_them(self) -> None:
        answer = search_answer({"account_id": LENDER, "trainer_name": "P",
                                "inheritance": inheritance(left_pink_factors=3302, right_blue_factors=0)})
        item = self.search({}, FakeTransport(answer))["items"][0]
        self.assertEqual([(s["name"], s["stars"]) for s in item["sparks"]["left"]], [("Medium", 2)])
        self.assertEqual(item["sparks"]["right"], [])
        self.assertNotIn("left", self.search({}, FakeTransport(search_answer()))["items"][0]["sparks"])

    def test_decoding_rules(self) -> None:
        self.assertEqual(factors.split(3303), (330, 3))
        self.assertEqual(factors.split(109), (10, 9))


class KeptLineageTest(SearchTestBase):
    def test_search_keeps_the_lineage_for_later_use_without_network(self) -> None:
        out = self.search({"main_parent_id": [900201]}, FakeTransport(search_answer()))
        self.assertEqual(out["kept_lenders"], 1)
        with db.transaction(self.db_path, write=False) as conn:
            record = lender.read_cached(conn, self.account_id, LENDER)
            self.assertIsNone(lender.read_cached(conn, self.other_id, LENDER))   # isolement entre comptes
        self.assertEqual((record["outcome"], record["card_id"], record["left_card_id"], record["right_card_id"]),
                         ("ok", 900201, 900101, None))
        self.assertEqual(record["route"], umamoe_client.SEARCH_ROUTE)
        self.assertEqual(record["wins"], {"main": [1], "left": None, "right": None})
        self.assertEqual(record["trainer_name"], "Prêteur factice")
        self.assertEqual(record["fetched_at"], out["requested_at"])

        # Fiche de run : le parent emprunté se résout sans appel.
        transport = FakeTransport()
        with mock.patch.object(lender, "TRANSPORT", transport):
            run_id = self.build_tree()["run"]
            run = self.get(f"run:{run_id}")["item"]
            self.tool("prep_update", {"node": "run", "id": run_id, "base_revision": run["revision"], "changes": {
                "parents": {"owned": {"veteran_id": 5002}, "borrowed": {"lender_id": LENDER, "card_id": 900201}}}})
            run = self.get(f"run:{run_id}")["item"]
        block = run["parents"]["affinity"]
        self.assertTrue(block["available"], block)
        self.assertEqual(block["borrowed_source"]["source"], "umamoe")
        self.assertIn("recherche", block["borrowed_source"]["source_label"])
        self.assertEqual(run["parents"]["borrowed"]["lender"]["name"], "Prêteur factice")
        self.assertEqual(transport.requests, [])

        # calc affinity : même relevé, aucun appel.
        with mock.patch.dict(os.environ, {"PADDOCK_UMAMOE_API_KEY": KEY}), \
                mock.patch.object(lender, "TRANSPORT", transport):
            with db.transaction(self.db_path, write=False) as conn:
                ctx = ToolContext(conn, self.account_id, db_path=self.db_path)
                result = TOOLS["calc"].handler(ctx, {"name": "affinity", "args": {
                    "trainee_card_id": 900101, "parent1_id": 5002, "borrowed": {"lender_id": LENDER}}})
        self.assertEqual(result["borrowed"]["source"], "umamoe")
        self.assertEqual(transport.requests, [])

    def test_malformed_results_are_not_kept(self) -> None:
        broken = {"account_id": OTHER_LENDER, "trainer_name": "Q", "inheritance": inheritance(
            account_id=OTHER_LENDER, main_parent_id="x")}
        not_digits = {"account_id": "abc", "trainer_name": "R", "inheritance": inheritance(account_id="abc")}
        out = self.search({}, FakeTransport(search_answer(broken, not_digits)))
        self.assertEqual(out["kept_lenders"], 0)
        with db.transaction(self.db_path, write=False) as conn:
            self.assertIsNone(lender.read_cached(conn, self.account_id, OTHER_LENDER))

    def test_profile_reading_with_more_wins_is_not_overwritten(self) -> None:
        lender._store(self.db_path, self.account_id, {
            "lender_id": LENDER, "outcome": "ok", "card_id": 900201, "left_card_id": 900101, "right_card_id": None,
            "wins": {"main": [1], "left": [1], "right": None}, "message": "", "route": umamoe_client.PROFILE_ROUTE,
            "http_status": 200, "fetched_at": "2026-12-19T05:00:00Z", "trainer_name": "Prêteur factice",
            "parent_rank": 18294})
        out = self.search({}, FakeTransport(search_answer()))
        self.assertEqual(out["kept_lenders"], 0)
        with db.transaction(self.db_path, write=False) as conn:
            record = lender.read_cached(conn, self.account_id, LENDER)
        self.assertEqual(record["route"], umamoe_client.PROFILE_ROUTE)
        # Autre parent partagé depuis : la recherche, plus récente, remplace le relevé.
        changed = search_answer({"account_id": LENDER, "trainer_name": "Prêteur factice",
                                 "inheritance": inheritance(main_parent_id=900101)})
        self.assertEqual(self.search({}, FakeTransport(changed))["kept_lenders"], 1)


class GuideSectionTest(SearchTestBase):
    def test_guide_explains_the_search(self) -> None:
        load_domains()
        text = guide.guide_text()
        self.assertIn("## Recherche de parents (parent_search)", text)
        for word in ("3303", "famille factor", "over 10000", "non vérifié", "lignée", "sort_by"):
            self.assertIn(word, text)
