"""Tris de chaque kind (roster, référentiel, notes, préparations), par l'outil générique list du socle : ordre attendu,
départage par identifiant, valeurs absentes en dernier, pagination sans doublon ni manque, isolement des comptes ;
filtres de niveau des cartes et des umas possédées ; marque « possédée » dans les listes du référentiel."""

from __future__ import annotations

from typing import Any

from paddock.core import db, mcp, toolkit
from paddock.core.toolkit import ToolContext, ToolError
from paddock.knowledge import tools as _knowledge  # noqa: F401  (déclare les kinds)
from paddock.prep import tools as _prep  # noqa: F401
from paddock.ref import tools as _ref  # noqa: F401
from paddock.roster import tools as _roster  # noqa: F401
from tests import sort_fixtures
from tests.support import DbTestCase


class SortTestCase(DbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.other_id = self.add_account("autre")
        with db.transaction(self.db_path) as conn:
            sort_fixtures.fill_reference(conn)
            sort_fixtures.fill_roster(conn, self.account_id, self.other_id)
            sort_fixtures.fill_notes(conn, self.account_id, self.other_id)
            sort_fixtures.fill_preps(conn, self.account_id, self.other_id)

    def call(self, kind: str, sort: str | None = None, direction: str | None = None, filters: dict | None = None,
             offset: int = 0, limit: int = 50, account_id: int | None = None) -> dict[str, Any]:
        args = {"kind": kind, "filters": filters or {}, "offset": offset, "limit": limit, "sort": sort,
                "direction": direction}
        account = account_id or self.account_id
        with db.transaction(self.db_path, write=False) as conn:
            return mcp.GENERICS["list"].handler(ToolContext(conn, account), args, {"id": account})

    def ids(self, kind: str, sort: str | None = None, direction: str | None = None, **kwargs: Any) -> list:
        return [item["id"] for item in self.call(kind, sort, direction, **kwargs)["items"]]

    def assert_orders(self, kind: str, expected: dict[str, list], filters: dict | None = None) -> None:
        for spec, ids in expected.items():
            sort, _, direction = spec.partition(":")
            with self.subTest(kind=kind, sort=spec):
                self.assertEqual(self.ids(kind, sort, direction or None, filters=filters), ids)

    def assert_pages(self, kind: str, sort: str, filters: dict | None = None) -> None:
        full = self.ids(kind, sort, filters=filters)
        paged: list = []
        for offset in range(0, len(full) + 2, 2):
            paged += self.ids(kind, sort, filters=filters, offset=offset, limit=2)
        self.assertEqual(paged, full, f"{kind} {sort}")


class EveryDeclaredSortRunsTest(SortTestCase):
    def test_each_sort_of_each_kind(self) -> None:
        for kind in toolkit.KINDS.values():
            for sort in kind.sorts:
                for direction in toolkit.SORT_DIRECTIONS:
                    with self.subTest(kind=kind.name, sort=sort.key, direction=direction):
                        out = self.call(kind.name, sort.key, direction)
                        self.assertEqual(out["sort"]["key"], sort.key)
                        self.assertEqual(len(out["items"]), min(out["total"], 50))
                self.assert_pages(kind.name, sort.key)

    def test_listed_kinds_offer_sorts(self) -> None:
        for name in ("veteran", "owned_uma", "owned_support", "skill", "uma", "support_card", "character", "factor",
                     "race", "cm", "scenario", "note", "preparation"):
            self.assertTrue(toolkit.KINDS[name].sorts, name)


class VeteranSortTest(SortTestCase):
    def test_orders(self) -> None:
        self.assert_orders("veteran", {
            "rank_score": [12, 11, 13, 14], "rank_score:asc": [14, 11, 13, 12],
            "created_at": [14, 12, 13, 11], "name": [14, 11, 12, 13], "name:desc": [13, 12, 11, 14],
            "speed": [11, 13, 12, 14], "wiz": [13, 14, 12, 11], "stats_total": [13, 14, 12, 11],
            "apt_middle": [12, 11, 13, 14], "apt_long": [13, 11, 12, 14], "apt_turf": [13, 11, 12, 14],
            "best_distance": [12, 13, 11, 14], "best_style": [11, 14, 13, 12],
        }, filters={"status": "all"})

    def test_default_order_and_filters_unchanged(self) -> None:
        self.assertEqual(self.ids("veteran"), [11, 12, 13])
        self.assertEqual(self.ids("veteran", "rank_score"), [12, 11, 13])
        self.assertEqual(self.ids("veteran", "rank_score", filters={"distance": "long", "distance_min": "B"}), [13])

    def test_other_account_never_leaks(self) -> None:
        out = self.call("veteran", "rank_score", filters={"status": "all"})
        self.assertEqual(out["total"], 4)
        self.assertNotIn(21, [i["id"] for i in out["items"]])
        self.assertEqual(self.ids("veteran", "rank_score", account_id=self.other_id), [21])

    def test_aptitudes_are_grouped(self) -> None:
        sorts = {s.key: s for s in toolkit.KINDS["veteran"].sorts}
        self.assertEqual(sorts["apt_middle"].group, "Aptitude")
        self.assertEqual(sorts["apt_middle"].direction, "desc")
        self.assertEqual(sorts["name"].direction, "asc")


class OwnedSortTest(SortTestCase):
    def test_umas(self) -> None:
        self.assert_orders("owned_uma", {"name": [101, 102, 103], "name:desc": [103, 102, 101],
                                         "rarity": [102, 101, 103], "talent_level": [103, 101, 102],
                                         "obtained_at": [102, 101, 103]})

    def test_uma_level_filters(self) -> None:
        self.assertEqual(self.ids("owned_uma", filters={"min_rarity": 4}), [102])
        self.assertEqual(self.ids("owned_uma", filters={"min_talent_level": "2"}), [101, 103])
        for bad in ({"min_rarity": "x"}, {"min_rarity": 0}, {"min_talent_level": 9}):
            with self.assertRaises(ToolError):
                self.call("owned_uma", filters=bad)

    def test_supports(self) -> None:
        self.assert_orders("owned_support", {"name": [204, 202, 203, 201], "rarity": [201, 204, 203, 202],
                                             "type": [201, 203, 202, 204], "limit_break": [202, 201, 203, 204],
                                             "level": [204, 201, 202, 203], "obtained_at": [204, 202, 201, 203]})

    def test_support_level_filters(self) -> None:
        self.assertEqual(self.ids("owned_support", filters={"min_level": 40}), [201, 202, 204])
        self.assertEqual(self.ids("owned_support", filters={"max_level": "44"}), [202, 203])
        self.assertEqual(self.ids("owned_support", filters={"min_level": 35, "max_level": 45}), [201, 202])
        self.assertEqual(self.ids("owned_support", filters={"at_max_level": "yes"}), [202, 204])
        self.assertEqual(self.ids("owned_support", filters={"at_max_level": "no"}), [201, 203])
        self.assertEqual(self.ids("owned_support", "level", filters={"min_limit_break": 2}), [201, 202, 203])
        for bad in ({"min_level": "x"}, {"min_level": 0}, {"max_level": -1}, {"min_level": 45, "max_level": 40},
                    {"at_max_level": "peut-être"}):
            with self.assertRaises(ToolError, msg=bad):
                self.call("owned_support", filters=bad)

    def test_supports_isolated(self) -> None:
        self.assertNotIn(205, self.ids("owned_support", "level"))
        self.assertEqual(self.ids("owned_support", "level", account_id=self.other_id), [205])


class ReferenceSortTest(SortTestCase):
    def test_orders(self) -> None:
        self.assert_orders("skill", {"name": [302, 304, 303, 301], "rarity": [303, 302, 301, 304],
                                     "cost": [301, 304, 302, 303], "cost:desc": [302, 301, 304, 303]})
        self.assert_orders("uma", {"name": [104, 101, 102, 103], "rarity": [101, 104, 102, 103]})
        self.assert_orders("support_card", {"name": [204, 202, 205, 203, 201], "rarity": [201, 204, 205, 203, 202],
                                            "type": [201, 205, 203, 202, 204]})
        self.assert_orders("character", {"name": [2, 1, 3]})
        self.assert_orders("factor", {"name": [402, 403, 401], "stars": [401, 403, 402]})
        self.assert_orders("race", {"name": [502, 503, 501], "distance": [502, 501, 503]})
        self.assert_orders("cm", {"start_at": [603, 601, 602], "name": [602, 601, 603]})
        self.assert_orders("scenario", {"name": [702, 701], "start_at": [702, 701]})

    def test_name_filter_then_sort(self) -> None:
        self.assertEqual(self.ids("skill", filters={"name": "a"}), [301, 302, 304])    # ordre par défaut
        self.assertEqual(self.ids("skill", "name", filters={"name": "a"}), [302, 304, 301])
        self.assertEqual(self.ids("cm", "name", filters={"name": "o cup"}), [601, 603])

    def test_owned_mark_follows_the_account(self) -> None:
        umas = {i["id"]: i["owned"] for i in self.call("uma")["items"]}
        self.assertEqual(umas[101], {"rarity": 3, "talent_level": 2})
        self.assertIsNone(umas[104])
        cards = {i["id"]: i["owned"] for i in self.call("support_card")["items"]}
        self.assertEqual(cards[202], {"limit_break_count": 4, "level": 40, "max_level": 40})
        self.assertIsNone(cards[205])
        cards = {i["id"]: i["owned"] for i in self.call("support_card", account_id=self.other_id)["items"]}
        self.assertEqual(cards[205]["limit_break_count"], 4)
        self.assertIsNone(cards[202])
        with db.transaction(self.db_path, write=False) as conn:
            out = toolkit.KINDS["uma"].list(ToolContext(conn, None), {}, 0, 10)
        self.assertNotIn("owned", out["items"][0])


class NoteAndPrepSortTest(SortTestCase):
    def note_ids(self) -> dict[str, int]:
        with db.transaction(self.db_path, write=False) as conn:
            rows = conn.execute("SELECT id, body FROM knowledge_notes WHERE account_id = ?", (self.account_id,))
            return {r["body"].split()[-1]: r["id"] for r in rows}

    def test_notes(self) -> None:
        n = self.note_ids()
        one, two, untitled = n["un"], n["rapide"], n["titre"]
        self.assert_orders("note", {"updated_at": [two, one, untitled], "title": [two, untitled, one],
                                    "status": [untitled, one, two], "reviewed": [one, untitled, two]})
        default = self.ids("note")
        self.assertEqual(sorted(default), sorted([one, two, untitled]))
        self.assertEqual(self.ids("note", "title", filters={"query": "rapide"}), [two, one])
        self.assertEqual(self.call("note", "title", filters={"query": "rapide"})["total"], 2)

    def test_preparations(self) -> None:
        with db.transaction(self.db_path, write=False) as conn:
            p = {r["title"]: r["id"] for r in conn.execute("SELECT id, title FROM prep_preparations")}
        self.assertEqual(self.ids("preparation"), [p["milieu"], p["zénith"], p["Aube"]])
        self.assert_orders("preparation", {"updated_at": [p["milieu"], p["zénith"], p["Aube"]],
                                           "title": [p["Aube"], p["milieu"], p["zénith"]],
                                           "cm_date": [p["Aube"], p["zénith"], p["milieu"]],
                                           "cm_date:asc": [p["zénith"], p["Aube"], p["milieu"]]})
        self.assertNotIn(p["autre"], self.ids("preparation", "cm_date"))
