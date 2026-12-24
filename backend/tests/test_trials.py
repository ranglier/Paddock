"""Team Trials : équipe de 15 places et file de runs (docs/fr/team-trials.md). Référentiel et roster factices."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from paddock.core import db, toolkit
from paddock.core.toolkit import Conflict, NotFound, ToolError
from paddock.races import tools as races_tools  # noqa: F401  (déclare les outils)
from paddock.trials import model
from paddock.trials import tools as trials_tools  # noqa: F401  (déclare les outils)
from tests.test_prep_support import PrepTestCase, account_export, custom_veteran
from tests.test_roster_captures import capture_args, real, with_veterans

JUDGEMENTS = ("faible", "fragile", "à remplacer", "meilleur", "prioritaire", "insuffisant", "recommand")


class TrialsTestCase(PrepTestCase):
    def setUp(self) -> None:
        super().setUp()
        with db.transaction(self.db_path) as conn:
            import_id = conn.execute("SELECT MAX(id) FROM ref_imports").fetchone()[0]
            conn.execute("INSERT INTO ref_uma_cards (id, chara_id, name, title, import_id, updated_at) "
                         "VALUES (900102, 9001, '[Dusk Test] Alpha Runner', '[Dusk Test]', ?, "
                         "'2026-01-01T00:00:00Z')", (import_id,))
        self.import_roster(self.export_with_other_outfit())

    def export_with_other_outfit(self) -> dict[str, bytes]:
        return account_export([
            custom_veteran(5001, skills=[(190011, 3), (290001, 1), (290002, 1), (990011, 1), (777777, 1)]),
            custom_veteran(5002, card_id=900201, skills=[(290003, 1)], proper_distance_mile=7),
            custom_veteran(5004, card_id=900102, skills=[(290001, 1)], proper_distance_mile=8),
        ])

    def team(self, account_id: int | None = None, **args: Any) -> dict[str, Any]:
        return self.tool("trials_team", args, account_id)

    def slot(self, category: str, position: int, account_id: int | None = None) -> dict[str, Any]:
        block = next(c for c in self.team(account_id)["categories"] if c["category"] == category)
        return block["slots"][position - 1]

    def put(self, category: str, position: int, account_id: int | None = None, base_revision: int | None = None,
            **fields: Any) -> dict[str, Any]:
        if base_revision is None:
            base_revision = self.slot(category, position, account_id)["revision"]
        return self.tool("trials_slot_set", {"category": category, "position": position,
                                             "base_revision": base_revision, **fields}, account_id)

    def line(self, title: str, account_id: int | None = None, **fields: Any) -> dict[str, Any]:
        return self.tool("trials_queue_add", {"title": title, "category": "mile", **fields}, account_id)["item"]

    def queue(self, account_id: int | None = None) -> list[dict[str, Any]]:
        return self.team(account_id)["queue"]["items"]

    def titles(self) -> list[str]:
        return [i["title"] for i in self.queue()]

    def change(self, item: dict[str, Any], account_id: int | None = None, **changes: Any) -> dict[str, Any]:
        return self.tool("trials_queue_update", {"id": item["id"], "base_revision": item["revision"],
                                                 "changes": changes}, account_id)["item"]


class SlotsTest(TrialsTestCase):
    def test_empty_team_has_fifteen_places(self) -> None:
        team = self.team()
        self.assertEqual([c["category"] for c in team["categories"]], ["sprint", "mile", "medium", "long", "dirt"])
        self.assertEqual([len(c["slots"]) for c in team["categories"]], [3] * 5)
        self.assertEqual((team["filled"], team["empty"]), (0, 15))
        self.assertEqual(team["categories"][4]["surface"], "dirt")
        self.assertEqual(team["categories"][4]["distance"], "mile")
        first = team["categories"][0]["slots"][0]
        self.assertEqual((first["position"], first["revision"], first["veteran"], first["updated_at"]),
                         (1, 0, None, None))
        self.assertIn("non vérifié", team["scoring"])

    def test_put_a_veteran_and_read_the_facts(self) -> None:
        out = self.put("mile", 2, veteran_id=5001, style="pace", note="essai")
        slot = self.slot("mile", 2)
        self.assertEqual(out["slot"], slot)
        self.assertEqual((slot["revision"], slot["style"], slot["note"]), (1, "pace", "essai"))
        self.assertIsNotNone(slot["updated_at"])
        vet = slot["veteran"]
        self.assertEqual((vet["id"], vet["card_id"], vet["chara_id"]), (5001, 900101, 9001))
        self.assertEqual((vet["name"], vet["title"]), ("[Dawn Test] Alpha Runner", "[Dawn Test]"))
        self.assertEqual(vet["stats"], {"speed": 1100, "stamina": 800, "power": 900, "guts": 400, "wiz": 600})
        self.assertEqual(vet["rank_score"], 12000)
        self.assertEqual(vet["aptitudes"], {"turf": "A", "mile": "C", "pace": "C"})
        self.assertEqual(vet["below_a"], ["mile", "pace"])
        # 290001 et 990011 blancs, 290002 doré, 190011 unique, 777777 absent du référentiel.
        self.assertEqual(vet["skills"], {"white": 2, "gold": 1, "unique": 1, "other": 1})
        self.assertEqual(vet["scenario"], {"id": 1, "name": "Test Scenario"})
        self.assertEqual((vet["provenance"], vet["status"], vet["capture"]), ("import", "in_game", None))
        self.assertTrue(vet["created_at"].startswith("2026-02-01"))
        self.assertEqual((self.team()["filled"], self.team()["empty"]), (1, 14))

    def test_dirt_reads_dirt_and_mile(self) -> None:
        self.put("dirt", 1, veteran_id=5004)
        vet = self.slot("dirt", 1)["veteran"]
        self.assertEqual(vet["aptitudes"], {"dirt": "G", "mile": "S"})
        self.assertEqual(vet["below_a"], ["dirt"])

    def test_only_given_fields_change_then_remove(self) -> None:
        self.put("long", 1, veteran_id=5001, style="late", note="n")
        slot = self.put("long", 1, style="end")["slot"]
        self.assertEqual((slot["veteran"]["id"], slot["style"], slot["note"], slot["revision"]), (5001, "end", "n", 2))
        slot = self.put("long", 1, veteran_id=None)["slot"]
        self.assertEqual((slot["veteran"], slot["style"], slot["revision"]), (None, "end", 3))
        slot = self.put("long", 1, style=None, note="")["slot"]
        self.assertEqual((slot["style"], slot["note"]), (None, ""))
        self.assertEqual(self.count("roster_veterans"), 5)   # 5001, 5002, 5003 (sortie), 5004 et 6001

    def test_stale_or_missing_revision_is_refused(self) -> None:
        self.put("mile", 1, veteran_id=5001)
        for base in (0, 2):
            with self.subTest(base=base), self.assertRaises(Conflict):
                self.put("mile", 1, base_revision=base, veteran_id=5002)
        with self.assertRaises(ToolError):
            self.tool("trials_slot_set", {"category": "mile", "position": 1, "veteran_id": 5002})
        with self.assertRaises(Conflict):
            self.put("mile", 2, base_revision=1, veteran_id=5002)
        self.assertEqual(self.slot("mile", 1)["veteran"]["id"], 5001)

    def test_invalid_arguments(self) -> None:
        for args in ({"category": "marathon"}, {"position": 4}, {"position": 0}, {"style": "galop"},
                     {"note": "x" * (model.NOTE_MAX + 1)}, {"score": 3}, {"veteran_id": "abc"}, {}):
            with self.subTest(args=args), self.assertRaises(ToolError):
                self.tool("trials_slot_set", {"category": "mile", "position": 1, "base_revision": 0, **args})
        with self.assertRaises(NotFound):
            self.put("mile", 1, veteran_id=424242)

    def test_huge_identifiers_are_refused_in_french(self) -> None:
        for huge in (10 ** 30, -10 ** 30, "9" * 30, "9" * 5000):
            with self.subTest(huge=str(huge)[:8]):
                for call in (lambda v=huge: self.put("mile", 1, veteran_id=v), lambda v=huge: self.team(line_id=v),
                             lambda v=huge: self.line("x", run_id=v),
                             lambda v=huge: self.change({"id": v, "revision": 1}, title="x")):
                    with self.assertRaisesRegex(ToolError, "trop grand|identifiant entier attendu"):
                        call()

    def test_same_character_in_two_outfits_is_reported_not_blocked(self) -> None:
        self.put("mile", 1, veteran_id=5001)
        self.assertEqual(self.team()["duplicates"], [])
        out = self.put("dirt", 3, veteran_id=5004)
        expected = [{"chara_id": 9001, "name": "Alpha Runner", "places": [
            {"category": "mile", "position": 1, "veteran_id": 5001},
            {"category": "dirt", "position": 3, "veteran_id": 5004}]}]
        self.assertEqual(out["duplicates"], expected)
        self.assertEqual(self.team()["duplicates"], expected)
        self.put("mile", 2, veteran_id=5002)
        self.assertEqual(len(self.team()["duplicates"]), 1)

    def test_unknown_card_is_not_checked(self) -> None:
        self.import_roster(account_export([custom_veteran(5009, card_id=999999)]))
        self.put("mile", 1, veteran_id=5009)
        team = self.team()
        self.assertEqual((team["duplicates"], team["chara_unknown"]), ([], [5009]))

    def test_veteran_out_of_the_game_stays_and_is_marked(self) -> None:
        self.put("mile", 1, veteran_id=5001)
        self.import_roster(account_export([custom_veteran(5002, card_id=900201)]))
        vet = self.slot("mile", 1)["veteran"]
        self.assertEqual((vet["id"], vet["status"]), (5001, "left"))
        self.assertIsNotNone(vet["left_at"])

    def test_coverage_counts_distinct_characters(self) -> None:
        coverage = {c["category"]: c["coverage"] for c in self.team()["categories"]}
        # Mile : 5002 (A) et 5004 (S) ; Medium : 5001 et 5004 sont le même personnage, 5002 un autre.
        self.assertEqual(coverage["mile"]["veteran_characters"], 2)
        self.assertEqual(coverage["medium"]["veteran_characters"], 2)
        self.assertEqual(coverage["sprint"]["veteran_characters"], 0)
        self.assertEqual(coverage["dirt"]["veteran_characters"], 0)
        # Umas possédées 900101 et 900201 : aptitudes de base Medium et Long A, Mile C.
        self.assertEqual(coverage["medium"]["owned_characters"], 2)
        self.assertEqual(coverage["mile"]["owned_characters"], 0)

    def test_two_accounts_are_isolated(self) -> None:
        self.put("mile", 1, veteran_id=5001, note="à moi")
        other = self.team(self.other_id)
        self.assertEqual(other["filled"], 0)
        self.assertEqual({c["coverage"]["veteran_characters"] for c in other["categories"]}, {0, 1})
        with self.assertRaises(NotFound):
            self.put("mile", 1, self.other_id, veteran_id=5001)
        self.put("mile", 1, self.other_id, veteran_id=6001)
        self.assertEqual(self.slot("mile", 1)["veteran"]["id"], 5001)
        self.assertEqual(self.slot("mile", 1, self.other_id)["veteran"]["id"], 6001)

    def test_deleting_an_account_deletes_its_data(self) -> None:
        self.put("mile", 1, self.other_id, veteran_id=6001)
        self.line("x", self.other_id)
        with db.transaction(self.db_path) as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (self.other_id,))
        self.assertEqual((self.count("trials_slots"), self.count("trials_queue")), (0, 0))


class WithoutReferenceTest(PrepTestCase):
    with_reference = False

    def test_unknown_stays_unknown(self) -> None:
        self.tool("trials_slot_set", {"category": "mile", "position": 1, "base_revision": 0, "veteran_id": 5001})
        team = self.tool("trials_team", {})
        mile = team["categories"][1]
        self.assertIsNone(mile["slots"][0]["veteran"]["skills"])
        self.assertEqual(mile["coverage"], {"veteran_characters": None, "owned_characters": None})
        self.assertEqual(team["chara_unknown"], [5001])


class CaptureTest(TrialsTestCase):
    def capture(self) -> dict[str, Any]:
        return self.tool("capture_create", capture_args())["item"]

    def test_capture_can_be_placed_unknown_stays_unknown(self) -> None:
        made = self.capture()
        self.put("medium", 1, veteran_id=made["id"], style="late")
        vet = self.slot("medium", 1)["veteran"]
        self.assertEqual(vet["provenance"], "capture")
        self.assertEqual(vet["capture"]["captured_at"], "2026-12-18")
        self.assertEqual(vet["scenario"], {"id": None, "name": None})
        self.assertEqual(vet["skills"], {"white": 2, "gold": 0, "unique": 1, "other": 0})

    def test_merge_moves_the_place_to_the_real_veteran(self) -> None:
        made = self.capture()
        self.put("medium", 1, veteran_id=made["id"], note="gardée")
        self.import_roster(with_veterans(real(7001)))
        slot = self.slot("medium", 1)
        self.assertEqual((slot["veteran"]["id"], slot["note"], slot["revision"]), (7001, "gardée", 2))

    def test_merge_report_and_other_account_untouched(self) -> None:
        self.import_roster(with_veterans(real(7001, rank_score=12500)))
        made = self.capture()
        other = self.tool("capture_create", capture_args(), self.other_id)["item"]
        self.put("medium", 1, veteran_id=made["id"])
        self.put("medium", 1, self.other_id, veteran_id=other["id"])
        out = self.tool("capture_confirm", {"id": made["id"], "veteran_id": 7001, "base_revision": 1})
        self.assertEqual(out["inherited"]["trials_places"], [{"category": "medium", "position": 1}])
        self.assertEqual(self.slot("medium", 1)["veteran"]["id"], 7001)
        self.assertEqual(self.slot("medium", 1, self.other_id)["veteran"]["id"], other["id"])

    def test_deleting_a_capture_frees_the_place(self) -> None:
        made = self.capture()
        self.put("medium", 1, veteran_id=made["id"], style="late")
        out = self.tool("capture_delete", {"id": made["id"], "base_revision": 1})
        self.assertEqual(out["removed_from_trials"], [{"category": "medium", "position": 1}])
        slot = self.slot("medium", 1)
        self.assertEqual((slot["veteran"], slot["style"], slot["revision"]), (None, "late", 2))


    def test_race_and_place_both_follow_the_capture(self) -> None:
        """Même saisie relevée en course et posée dans l'équipe : la fusion et la suppression traitent les deux."""
        self.import_roster(with_veterans(real(7001, rank_score=12500)))
        prep = self.tool("prep_create", {"title": "CM"})["preparation"]["id"]
        for number, (tool, extra, expected) in enumerate((("capture_confirm", {"veteran_id": 7001}, 7001),
                                                          ("capture_delete", {}, None)), start=1):
            with self.subTest(tool=tool):
                made = self.capture()
                self.put("medium", number, veteran_id=made["id"])
                entry = self.tool("entry_create", {"preparation_id": prep, "date": "2026-12-01", "source": "video",
                    "races": [{"number": 1, "team": [{"veteran_id": made["id"], "place": 2}]}]})["entry"]
                self.tool(tool, {"id": made["id"], "base_revision": 1, **extra})
                runner = self.conn().execute(
                    "SELECT t.trained_chara_id, t.card_id FROM race_runners t JOIN race_results r ON r.id = t.race_id "
                    "WHERE r.entry_id = ?", (entry["id"],)).fetchone()
                self.assertEqual(tuple(runner), (expected, 900101))
                vet = self.slot("medium", number)["veteran"]
                self.assertEqual(vet and vet["id"], expected)


class MigrationTest(unittest.TestCase):
    def test_applies_on_a_base_already_at_021(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "paddock.db"
            before = [f for f in db.migration_files() if f[0] <= 21]
            with mock.patch.object(db, "migration_files", return_value=before):
                db.migrate(path)
            with db.transaction(path) as conn:
                self.assertEqual(max(db.applied_migrations(conn)), 21)
                account = db.insert(conn, "users", {"username": "a", "password_hash": "x"})
            db.migrate(path)
            with db.transaction(path) as conn:
                self.assertIn(22, db.applied_migrations(conn))
                conn.execute("INSERT INTO trials_slots (account_id, category, position) VALUES (?, 'mile', 1)",
                             (account,))
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])


class QueueTest(TrialsTestCase):
    def test_lines_keep_the_order_they_were_given(self) -> None:
        for title in ("C", "A", "B"):
            self.line(title)
        self.assertEqual(self.titles(), ["C", "A", "B"])
        self.assertEqual([i["position"] for i in self.queue()], [1, 2, 3])
        self.line("tête", position=1)
        self.assertEqual(self.titles(), ["tête", "C", "A", "B"])
        self.line("fin", position=99)
        self.assertEqual(self.titles(), ["tête", "C", "A", "B", "fin"])

    def test_nothing_but_a_reorder_changes_the_order(self) -> None:
        """Modifier une ligne, remplir une place ou importer le roster ne déplace aucune ligne."""
        lines = [self.line(t, category=c) for t, c in (("C", "dirt"), ("A", "sprint"), ("B", "mile"))]
        self.change(lines[2], title="B2", reason="pour essayer", category="long", slot=1)
        self.put("dirt", 1, veteran_id=5001)
        self.put("sprint", 1, veteran_id=5004)
        self.import_roster(self.export_with_other_outfit())
        self.assertEqual(self.titles(), ["C", "A", "B2"])

    def test_reorder(self) -> None:
        for title in ("A", "B", "C"):
            self.line(title)
        a, b, c = self.queue()
        order = [{"id": i["id"], "base_revision": i["revision"]} for i in (c, b, a)]
        out = self.tool("trials_queue_reorder", {"lines": order})
        self.assertEqual(self.titles(), ["C", "B", "A"])
        self.assertEqual([(i["id"], i["position"]) for i in out["order"]], [(c["id"], 1), (b["id"], 2), (a["id"], 3)])
        # B n'a pas bougé : sa révision non plus ; les deux autres ont changé.
        self.assertEqual([i["revision"] for i in self.queue()], [2, 1, 2])
        self.assertEqual([i["revision"] for i in out["order"]], [2, 1, 2])
        with self.assertRaises(Conflict):
            self.tool("trials_queue_reorder", {"lines": order})
        self.assertEqual(self.titles(), ["C", "B", "A"])

    def test_reorder_needs_the_whole_queue(self) -> None:
        a, b = self.line("A"), self.line("B")
        rows = [{"id": i["id"], "base_revision": 1} for i in (b, a)]
        with self.assertRaises(Conflict):
            self.tool("trials_queue_reorder", {"lines": rows[:1]})
        for bad in ([rows[0], rows[0]], [], "x", [{"id": a["id"]}, rows[0]], [1, 2]):
            with self.subTest(bad=bad), self.assertRaises(ToolError):
                self.tool("trials_queue_reorder", {"lines": bad})
        self.line("C")
        with self.assertRaises(Conflict):
            self.tool("trials_queue_reorder", {"lines": rows})
        self.assertEqual(self.titles(), ["A", "B", "C"])

    def test_close_and_reopen(self) -> None:
        a, b, c = self.line("A"), self.line("B"), self.line("C")
        done = self.change(a, state="done")
        self.assertEqual((done["state"], done["state_label"], done["position"]), ("done", "faite", None))
        self.assertIsNotNone(done["closed_at"])
        self.assertEqual(self.titles(), ["B", "C"])
        self.assertEqual([i["position"] for i in self.queue()], [1, 2])
        self.assertEqual([i["revision"] for i in self.queue()], [1, 1])
        self.change(b, state="dropped")
        closed = self.team()["closed"]
        self.assertEqual({(i["title"], i["state"]) for i in closed["items"]}, {("A", "done"), ("B", "dropped")})
        self.assertEqual(closed["total"], 2)
        self.assertEqual(len(self.team(closed_limit=1)["closed"]["items"]), 1)
        back = self.change(done, state="todo")
        self.assertEqual((back["position"], back["closed_at"]), (2, None))
        self.assertEqual(self.titles(), ["C", "A"])
        self.assertEqual(c["revision"], self.queue()[0]["revision"])

    def test_stale_revision_is_refused(self) -> None:
        item = self.line("A")
        self.change(item, title="A2")
        with self.assertRaises(Conflict):
            self.change(item, title="A3")
        with self.assertRaises(ToolError):
            self.tool("trials_queue_update", {"id": item["id"], "changes": {"title": "x"}})
        self.assertEqual(self.titles(), ["A2"])

    def test_invalid_lines(self) -> None:
        for fields in ({"title": " "}, {"title": "x", "category": "x"}, {"title": "x", "slot": 4},
                       {"title": "x" * (model.TITLE_MAX + 1)}, {"title": "x", "reason": "y" * (model.REASON_MAX + 1)},
                       {"title": "x", "position": 0}, {"title": "x", "priority": 1}, {"title": "x", "state": "done"}):
            with self.subTest(fields=str(fields)[:60]), self.assertRaises(ToolError):
                self.tool("trials_queue_add", {"category": "mile", **fields})
        with self.assertRaises(ToolError):
            self.tool("trials_queue_add", {"title": "sans catégorie"})
        item = self.line("A")
        for changes in ({}, {"state": "x"}, {"position": 1}, {"category": None}):
            with self.subTest(changes=changes), self.assertRaises(ToolError):
                self.change(item, **changes)

    def test_linked_run(self) -> None:
        ids = self.build_tree()
        item = self.line("Run Mile", slot=2, run_id=ids["run"])
        self.assertEqual((item["category"], item["slot"]), ("mile", 2))
        self.assertEqual(item["run"], {"id": ids["run"], "label": "principale", "kind": "build",
                                       "preparation_id": ids["prep"], "preparation_title": "CM de test",
                                       "card_id": 900101, "uma": "[Dawn Test] Alpha Runner", "cut": False})
        self.assertIsNone(self.change(item, run_id=None, slot=None)["run"])
        parent = self.line("Parent", run_id=ids["parent_run"])
        self.assertEqual(parent["run"]["card_id"], 900201)

    def test_deleted_run_leaves_the_line(self) -> None:
        ids = self.build_tree()
        self.line("Run Mile", run_id=ids["run"])
        run = self.get(f"run:{ids['run']}")["item"]
        self.tool("prep_remove", {"node": "run", "id": ids["run"], "base_revision": run["revision"]})
        self.assertEqual([(i["title"], i["run"]) for i in self.queue()], [("Run Mile", None)])
        self.assertEqual(self.queue()[0]["revision"], 2)

    def test_deleted_preparation_bumps_the_line_once_and_unlinking_too(self) -> None:
        ids = self.build_tree()
        linked, unlinked = self.line("A", run_id=ids["run"]), self.line("B", run_id=ids["run"])
        self.assertEqual(self.change(unlinked, run_id=None)["revision"], 2)
        prep = self.get(ids["prep"])
        self.tool("prep_remove", {"node": "preparation", "id": ids["prep"], "base_revision": prep["revision"]})
        self.assertEqual([(i["run"], i["revision"]) for i in self.queue()], [(None, 2), (None, 2)])
        with self.assertRaises(Conflict):
            self.change(linked, title="A2")

    def test_run_of_another_account_is_refused(self) -> None:
        ids = self.build_tree()
        with self.assertRaises(NotFound):
            self.line("x", self.other_id, run_id=ids["run"])
        own = self.line("à moi", self.other_id)
        with self.assertRaises(NotFound):
            self.change(own, self.other_id, run_id=ids["run"])
        self.assertIsNone(self.queue(self.other_id)[0]["run"])

    def test_two_accounts_are_isolated(self) -> None:
        mine = self.line("à moi")
        self.assertEqual(self.queue(self.other_id), [])
        with self.assertRaises(NotFound):
            self.change(mine, self.other_id, title="vol")
        with self.assertRaises(NotFound):
            self.team(self.other_id, line_id=mine["id"])
        theirs = self.line("à elle", self.other_id)
        self.assertEqual(theirs["position"], 1)
        with self.assertRaises(ToolError):
            self.tool("trials_queue_reorder", {"lines": [{"id": mine["id"], "base_revision": 1}]}, self.other_id)
        self.change(theirs, self.other_id, state="done")
        self.assertEqual(self.team()["closed"]["total"], 0)
        self.assertEqual(self.titles(), ["à moi"])

    def test_open_lines_are_capped(self) -> None:
        for n in range(model.OPEN_MAX):
            self.line(f"L{n}")
        with self.assertRaises(ToolError):
            self.line("de trop")
        self.change(self.queue()[0], state="done")
        self.line("de nouveau")
        closed = self.team()["closed"]["items"][0]
        with self.assertRaises(ToolError):
            self.change(closed, state="todo")


class ResponseTest(TrialsTestCase):
    def pathological(self, size: int) -> str:
        """Texte dont chaque caractère en prend deux dans le JSON."""
        return ('"\\\n' * size)[:size - 1] + '"'

    def fill(self) -> None:
        ids = self.build_tree()
        prep = self.get(ids["prep"])
        self.tool("prep_update", {"node": "preparation", "id": ids["prep"], "base_revision": prep["revision"],
                                  "changes": {"title": self.pathological(200)}})
        run = self.get(f"run:{ids['run']}")["item"]
        self.tool("prep_update", {"node": "run", "id": ids["run"], "base_revision": run["revision"],
                                  "changes": {"label": self.pathological(200)}})
        for category in model.CATEGORIES:
            for position in (1, 2, 3):
                self.put(category, position, base_revision=0, veteran_id=5001, style="pace",
                         note=self.pathological(model.NOTE_MAX))
        fields = {"run_id": ids["run"], "slot": 1, "reason": self.pathological(model.REASON_MAX)}
        for _ in range(25):
            self.change(self.line(self.pathological(model.TITLE_MAX), **fields), state="done")
        for _ in range(model.OPEN_MAX):
            self.line(self.pathological(model.TITLE_MAX), **fields)

    def test_pathological_text_is_bounded_and_announced(self) -> None:
        self.fill()
        out = self.team(closed_limit=model.CLOSED_LIMIT_MAX)
        self.assertLess(len(json.dumps(out, ensure_ascii=False)), 60_000)
        self.assertEqual(len(out["queue"]["items"]), model.OPEN_MAX)
        self.assertEqual(out["trimmed"][:2], ["reasons", "closed"])
        closed = out["closed"]
        self.assertEqual((closed["total"], closed["next_offset"]), (25, len(closed["items"])))
        self.assertGreater(len(closed["items"]), 0)
        # Toutes les lignes closes restent atteignables, page après page.
        seen, offset = [], 0
        while offset is not None:
            page = self.team(closed_limit=model.CLOSED_LIMIT_MAX, closed_offset=offset)["closed"]
            seen += [i["id"] for i in page["items"]]
            offset = page["next_offset"]
        self.assertEqual(len(set(seen)), 25)
        self.assertEqual(len(seen), 25)
        # Chaque texte raccourci porte sa marque ; la lecture d'une seule ligne ou d'une seule place le rend entier.
        for slot in (s for c in out["categories"] for s in c["slots"]):
            self.assertEqual(slot["note_cut"], len(slot["note"]) < model.NOTE_MAX)
        slot = self.team(category="mile", position=1)["slot"]
        self.assertEqual((len(slot["note"]), slot["note_cut"]), (model.NOTE_MAX, False))
        line = self.team(line_id=out["queue"]["items"][0]["id"])["line"]
        self.assertEqual((len(line["reason"]), len(line["title"]), line["run"]["cut"]),
                         (model.REASON_MAX, model.TITLE_MAX, False))

    def test_last_step_holds_whatever_the_names(self) -> None:
        """Noms du référentiel démesurés : la dernière étape raccourcit aussi les intitulés et les noms."""
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE ref_uma_cards SET name = ?, title = ?", ('"' * 400, '"' * 400))
            conn.execute("UPDATE ref_characters SET name = ?", ('"' * 400,))
            conn.execute("UPDATE ref_scenarios SET name = ?", ('"' * 400,))
        self.fill()
        out = self.team(closed_limit=model.CLOSED_LIMIT_MAX)
        self.assertLess(len(json.dumps(out, ensure_ascii=False)), 60_000)
        self.assertEqual(out["trimmed"], ["reasons", "closed", "notes", "runs", "titles"])
        self.assertTrue(out["queue"]["items"][0]["title_cut"])

    def test_ordinary_answer_is_not_trimmed(self) -> None:
        self.put("mile", 1, veteran_id=5001, note="n")
        item = self.line("A", reason="r")
        out = self.team()
        self.assertIsNone(out["trimmed"])
        self.assertEqual((out["queue"]["items"][0]["reason_cut"], out["queue"]["items"][0]["title_cut"]),
                         (False, False))
        self.assertFalse(self.slot("mile", 1)["note_cut"])
        self.assertIsNone(out["closed"]["next_offset"])
        self.change(item, state="done")
        self.change(self.line("B"), state="done")
        self.assertEqual({i["title"]: i["has_reason"] for i in self.team()["closed"]["items"]},
                         {"A": True, "B": False})

    def test_read_one_place(self) -> None:
        self.put("mile", 2, veteran_id=5001, note="n")
        self.assertEqual(self.team(category="mile", position=2)["slot"], self.slot("mile", 2))
        self.assertIsNone(self.team(self.other_id, category="mile", position=2)["slot"]["veteran"])
        for args in ({"category": "mile"}, {"position": 1}, {"category": "x", "position": 1},
                     {"category": "mile", "position": 1, "line_id": 1}):
            with self.subTest(args=args), self.assertRaises(ToolError):
                self.team(**args)

    def test_worst_case_is_bounded(self) -> None:
        ids = self.build_tree()
        for category in model.CATEGORIES:
            for position in (1, 2, 3):
                self.put(category, position, base_revision=0, veteran_id=5001, style="pace",
                         note='"' * model.NOTE_MAX)
        for _ in range(12):
            self.change(self.line('"' * model.TITLE_MAX, run_id=ids["run"]), state="done")
        for _ in range(model.OPEN_MAX):
            self.line('"' * model.TITLE_MAX, reason='"' * model.REASON_MAX, run_id=ids["run"])
        out = self.team(closed_limit=model.CLOSED_LIMIT_MAX)
        self.assertLess(len(json.dumps(out, ensure_ascii=False)), 60_000)
        first = out["queue"]["items"][0]
        self.assertTrue(first["reason_cut"])
        self.assertLess(len(first["reason"]), model.REASON_MAX)
        full = self.team(line_id=first["id"])["line"]
        self.assertEqual((len(full["reason"]), full["reason_cut"]), (model.REASON_MAX, False))

    def test_no_judgement_and_guide_states_the_line(self) -> None:
        self.put("mile", 1, veteran_id=5001)
        self.line("A")
        text = json.dumps(self.team(), ensure_ascii=False).lower()
        for word in JUDGEMENTS:
            self.assertNotIn(word, text)
        guide = toolkit.GUIDE_SECTIONS["Team Trials : équipe et file de runs"]
        self.assertIn("jamais calculé", guide)
        self.assertIn("barème", guide)
        self.assertIn("non vérifié", guide)
        for name in ("trials_team", "trials_slot_set", "trials_queue_add", "trials_queue_update",
                     "trials_queue_reorder"):
            self.assertEqual(toolkit.TOOLS[name].write, name != "trials_team")
