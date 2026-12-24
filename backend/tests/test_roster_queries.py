"""Kinds et outils du roster exposés au connecteur : filtres, pagination, fraîcheur, isolement des comptes."""

from __future__ import annotations

from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext, ToolError
from paddock.roster import importer, parser
from paddock.roster import tools  # noqa: F401  (déclare les kinds et outils)
from tests.support import DbTestCase
from tests.test_roster_support import LENDER_A, base_export, export, modified, veteran


class RosterToolsTestCase(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.import_files(base_export())

    def import_files(self, files: dict[str, bytes], account_id: int | None = None) -> dict:
        with db.transaction(self.db_path) as conn:
            return importer.apply(conn, account_id or self.account_id, parser.parse_files(files), "sync")

    def call_list(self, kind: str, filters: dict | None = None, offset: int = 0, limit: int = 25,
                  account_id: int | None = None) -> dict:
        with db.transaction(self.db_path, write=False) as conn:
            ctx = ToolContext(conn, account_id or self.account_id)
            return toolkit.KINDS[kind].list(ctx, filters or {}, offset, limit)

    def call_get(self, kind: str, ident, account_id: int | None = None) -> dict:
        with db.transaction(self.db_path, write=False) as conn:
            return toolkit.KINDS[kind].get(ToolContext(conn, account_id or self.account_id), ident)

    def call_search(self, kind: str, query: str, account_id: int | None = None) -> list:
        with db.transaction(self.db_path, write=False) as conn:
            return toolkit.KINDS[kind].search(ToolContext(conn, account_id or self.account_id), query, 10)

    def call_tool(self, name: str, args: dict, account_id: int | None = None) -> dict:
        tool = toolkit.TOOLS[name]
        with db.transaction(self.db_path, write=tool.write) as conn:
            return tool.handler(ToolContext(conn, account_id or self.account_id), args)

    def ids(self, result: dict) -> list:
        return [item["id"] for item in result["items"]]


class KindsTest(RosterToolsTestCase):
    def test_kinds_are_account_scoped(self) -> None:
        for name in ("owned_uma", "owned_support", "veteran"):
            self.assertEqual(toolkit.KINDS[name].scope, "account")
        self.assertTrue(toolkit.TOOLS["annotate_veteran"].write)
        self.assertFalse(toolkit.TOOLS["roster_status"].write)

    def test_veteran_filter_several_styles(self) -> None:
        """style accepte plusieurs valeurs : au moins un des styles atteint l'aptitude minimale."""
        self.import_files(export(veterans=[
            {**veteran(5001, late=4), "proper_running_style_senko": 8},
            {**veteran(5002, late=8), "proper_running_style_senko": 5},
            {**veteran(5003, late=4), "proper_running_style_senko": 5}]))
        for value in ("pace,late", " pace , late ", "late,,pace", ["pace", "late"]):
            with self.subTest(value=value):
                self.assertEqual(self.ids(self.call_list("veteran", {"style": value})), [5001, 5002])
        self.assertEqual(self.call_list("veteran", {"style": "pace,late", "style_min": "C"})["total"], 3)
        self.assertEqual(self.ids(self.call_list("veteran", {"style": "pace"})), [5001])
        for value in ("pace,galop", ",", ["pace", 3], {"a": 1}):
            with self.subTest(value=value), self.assertRaises(ToolError):
                self.call_list("veteran", {"style": value})

    def test_owned_uma(self) -> None:
        result = self.call_list("owned_uma")
        self.assertEqual(result["total"], 3)
        self.assertEqual(self.ids(result), [900101, 900201, 900301])
        self.assertIn("last_import_at", result["freshness"])
        item = self.call_get("owned_uma", 900301)
        self.assertEqual((item["rarity"], [(k["skill_id"], k["level"]) for k in item["skills"]]), (5, [(1, 3)]))
        self.assertIn("freshness", item)
        self.assertEqual(self.ids(self.call_list("owned_uma", {"card_id": "900201"})), [900201])

    def test_owned_support_filters(self) -> None:
        self.assertEqual(self.ids(self.call_list("owned_support", {"min_limit_break": 2})), [30001, 30002])
        item = self.call_get("owned_support", "30002")
        self.assertEqual((item["level"], item["limit_break_count"]), (35, 2))

    def test_get_unknown_raises(self) -> None:
        for kind, ident in (("owned_uma", 1), ("owned_support", 1), ("veteran", 1), ("veteran", "abc")):
            with self.assertRaises(ToolError):
                self.call_get(kind, ident)

    def test_context_without_account_is_refused(self) -> None:
        with db.transaction(self.db_path, write=False) as conn:
            with self.assertRaises(ToolError):
                toolkit.KINDS["veteran"].list(ToolContext(conn, None), {}, 0, 10)


class VeteranFiltersTest(RosterToolsTestCase):
    def test_default_lists_in_game(self) -> None:
        self.assertEqual(self.ids(self.call_list("veteran")), [5001, 5002, 5003])

    def test_card_and_score(self) -> None:
        self.assertEqual(self.ids(self.call_list("veteran", {"card_id": 900101})), [5001, 5003])
        self.assertEqual(self.ids(self.call_list("veteran", {"min_score": 12000})), [5001, 5003])

    def test_aptitudes(self) -> None:
        self.assertEqual(self.ids(self.call_list("veteran", {"distance": "middle", "distance_min": "S"})), [5003])
        self.assertEqual(self.ids(self.call_list("veteran", {"distance": "middle"})), [5001, 5003])
        self.assertEqual(self.ids(self.call_list("veteran", {"style": "late", "style_min": "A"})), [5001, 5002])
        self.assertEqual(self.ids(self.call_list("veteran", {"style": "late", "style_min": 8})), [5002])
        self.assertEqual(self.ids(self.call_list("veteran", {"style": "pace", "style_min": "C"})), [5001, 5002, 5003])
        with self.assertRaises(ToolError):
            self.call_list("veteran", {"distance": "marathon"})
        with self.assertRaises(ToolError):
            self.call_list("veteran", {"distance": "middle", "distance_min": "Z"})

    def test_status_and_tag(self) -> None:
        self.import_files(modified(base_export(), "trained_chara_data.json", lambda d: d.pop()))
        self.assertEqual(self.ids(self.call_list("veteran")), [5001, 5002])
        self.assertEqual(self.ids(self.call_list("veteran", {"status": "left"})), [5003])
        self.assertEqual(self.ids(self.call_list("veteran", {"status": "all"})), [5001, 5002, 5003])
        self.call_tool("annotate_veteran", {"id": 5003, "tags": ["reserve"]})
        self.assertEqual(self.ids(self.call_list("veteran", {"tag": "reserve", "status": "all"})), [5003])
        self.assertEqual(self.ids(self.call_list("veteran", {"tag": "reserve"})), [])

    def test_skill_and_factor(self) -> None:
        files = modified(base_export(), "trained_chara_data.json",
                         lambda d: d[1].update({"skill_array": [{"skill_id": 77, "level": 1}],
                                                "factor_info_array": [{"factor_id": 3301, "level": 0}]}))
        self.import_files(files)
        self.assertEqual(self.ids(self.call_list("veteran", {"skill_id": 77})), [5002])
        self.assertEqual(self.ids(self.call_list("veteran", {"factor_id": 3301})), [5002])

    def test_pagination(self) -> None:
        self.import_files(export(veterans=[veteran(6000 + i) for i in range(30)]))
        first = self.call_list("veteran", {}, 0, 10)
        self.assertEqual((first["total"], len(first["items"])), (30, 10))
        last = self.call_list("veteran", {}, 25, 10)
        self.assertEqual(self.ids(last), [6025, 6026, 6027, 6028, 6029])
        capped = self.call_list("veteran", {}, 0, 1000)
        self.assertEqual(len(capped["items"]), toolkit.MAX_LIMIT if toolkit.MAX_LIMIT < 30 else 30)

    def test_get_full_veteran(self) -> None:
        vet = self.call_get("veteran", 5001)
        self.assertEqual(vet["aptitudes"]["middle"], "A")
        self.assertEqual(vet["aptitudes"]["turf"], "A")
        self.assertEqual([s["skill_id"] for s in vet["skills"]], [10001, 10002])
        self.assertEqual([f["factor_id"] for f in vet["factors"]], [101, 2013])
        self.assertEqual([a["position_id"] for a in vet["ancestors"]], [10, 20, 11, 12, 21, 22])
        parent2 = vet["ancestors"][1]
        self.assertEqual(parent2["lender_viewer_id"], LENDER_A)
        self.assertEqual([(f["factor_id"], f["level"]) for f in parent2["factors"]], [(101, 0)])
        self.assertEqual(parent2["saddles"], [1, 2])
        self.assertEqual(len(vet["deck"]), 6)
        self.assertEqual(vet["saddles"], [1, 3, 5])
        self.assertEqual(vet["status"], "in_game")
        self.assertIn("freshness", vet)

    def test_search(self) -> None:
        self.call_tool("annotate_veteran", {"id": 5002, "note": "Lignée vitesse"})
        hits = self.call_search("veteran", "vitesse")
        self.assertEqual([h["id"] for h in hits], [5002])
        self.assertEqual([h["id"] for h in self.call_search("veteran", "900201")], [5002])
        self.assertEqual([h["id"] for h in self.call_search("owned_support", "30003")], [30003])
        self.assertEqual(self.call_search("veteran", "%"), [])


class ToolsTest(RosterToolsTestCase):
    def test_annotate_and_read_back(self) -> None:
        result = self.call_tool("annotate_veteran", {"id": 5001, "tags": ["keep_parent", "candidate"],
                                                     "note": "à garder"})
        self.assertEqual(result["annotation"]["tags"], ["keep_parent", "candidate"])
        self.assertNotIn("prep_id", result["annotation"])
        result = self.call_tool("annotate_veteran", {"id": 5001, "note": "revu"})
        self.assertEqual(result["annotation"]["tags"], ["keep_parent", "candidate"])
        result = self.call_tool("annotate_veteran", {"id": 5001, "tags": []})
        self.assertEqual(result["annotation"]["tags"], [])
        self.assertEqual(self.call_get("veteran", 5001)["annotation"]["note"], "revu")
        self.assertNotIn("prep_id", self.call_get("veteran", 5001)["annotation"])

    def test_annotate_rejects_bad_input(self) -> None:
        for args in ({"id": 9999, "note": "x"}, {"id": 5001, "tags": ["favorite"]}, {"id": 5001},
                     {"id": 5001, "note": 3}, {"id": 5001, "inconnu": 1}):
            with self.assertRaises(ToolError, msg=args):
                self.call_tool("annotate_veteran", args)

    def test_prep_id_no_longer_accepted(self) -> None:
        """Revue de sécurité B3 et intégration C4 : prep_id n'était pas vérifié (préparation d'un autre compte) et
        doublait les rattachements prep_run_veterans, qui font foi. Il est refusé et rien n'est écrit."""
        for value in (4, None):
            with self.assertRaises(ToolError) as caught:
                self.call_tool("annotate_veteran", {"id": 5001, "note": "x", "prep_id": value})
            self.assertIn("prep_id", str(caught.exception))
        rows = self.conn().execute("SELECT COUNT(*) FROM roster_veteran_notes WHERE prep_id IS NOT NULL "
                                   "OR note = 'x'").fetchone()[0]
        self.assertEqual(rows, 0)

    def test_roster_status(self) -> None:
        self.import_files(modified(base_export(), "trained_chara_data.json", lambda d: d.pop()))
        status = self.call_tool("roster_status", {})
        self.assertEqual(status["umas"]["count"], 3)
        self.assertEqual(status["supports"]["count"], 3)
        self.assertEqual((status["veterans"]["in_game"], status["veterans"]["left"]), (2, 1))
        self.assertEqual(status["veterans"]["origin"], "sync")
        self.assertIsNotNone(status["veterans"]["last_import_at"])
        self.assertEqual(status["imports"], 2)


class IsolationTest(RosterToolsTestCase):
    def test_second_account_sees_nothing(self) -> None:
        other = self.add_account("autre")
        self.call_tool("annotate_veteran", {"id": 5001, "note": "secret"})
        for kind in ("owned_uma", "owned_support", "veteran"):
            self.assertEqual(self.call_list(kind, {"status": "all"} if kind == "veteran" else {},
                                            account_id=other)["total"], 0)
        for kind, ident in (("owned_uma", 900101), ("owned_support", 30001), ("veteran", 5001)):
            with self.assertRaises(ToolError):
                self.call_get(kind, ident, account_id=other)
        self.assertEqual(self.call_search("veteran", "secret", account_id=other), [])
        with self.assertRaises(ToolError):
            self.call_tool("annotate_veteran", {"id": 5001, "note": "x"}, account_id=other)
        status = self.call_tool("roster_status", {}, account_id=other)
        self.assertEqual((status["umas"]["count"], status["veterans"]["in_game"], status["imports"]), (0, 0, 0))
        self.assertIsNone(status["veterans"]["last_import_at"])

    def test_same_ids_in_two_accounts(self) -> None:
        other = self.add_account("autre")
        self.import_files(export(veterans=[veteran(5001, score=1)]), account_id=other)
        self.assertEqual(self.call_get("veteran", 5001, account_id=other)["rank_score"], 1)
        self.assertEqual(self.call_get("veteran", 5001)["rank_score"], 12000)
