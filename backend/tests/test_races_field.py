"""« Face au peloton » : médiane, minimum, maximum et effectif des fiches adverses, biais toujours écrit."""

from __future__ import annotations

import json

from paddock.core.toolkit import ToolError
from tests.test_races_support import STATS, RaceTestCase, sheet, twelve_sheets

BIAS = "fiches ouvertes par le joueur ; débuffeuses exclues"


class FieldTest(RaceTestCase):
    def run_of(self, prep_id: int) -> int:
        cand = self.tool("prep_add", {"node": "candidate", "parent_id": prep_id, "fields": {"card_id": 900101}})
        return self.tool("prep_add", {"node": "run", "parent_id": cand["item"]["id"], "fields": {
            "kind": "build", "stat_targets": {"guts": 400}}})["item"]["id"]

    def field(self, account_id: int | None = None, **args) -> dict:
        return self.tool("opponent_stats", args, account_id)["opponents"]

    def test_twelve_sheets_two_debuffers(self) -> None:
        prep_id = self.prep()
        run_id = self.run_of(prep_id)
        self.create(prep_id, opponents=twelve_sheets())
        got = self.field(preparation_id=prep_id)
        self.assertEqual((got["from"], got["count"], got["bias"], got["by_role_excluded"], got["last_entry_date"]),
                         ("Coupe inventée, 2000 m", 10, BIAS, {"debuffer": 2}, "2026-12-01"))
        for stat, shift in {"speed": 500, "stamina": 100, "power": 200, "guts": 0, "wiz": -100}.items():
            self.assertEqual(got[stat], {"min": 500 + shift, "median": 725 + shift, "max": 950 + shift, "count": 10})
        self.assertTrue(got["same_preparation"])
        self.assertNotIn("note", got)
        compare = self.tool("run_compare", {"run_id": run_id})
        self.assertEqual(compare["opponents"], got)
        node = self.get(f"run:{run_id}")
        self.assertEqual(node["opponents"], got)
        self.assertNotIn("opponents", node["item"])
        self.assertLessEqual(len(json.dumps(got, ensure_ascii=False)), 620)
        # Une seule fois : pas dans l'arbre de la préparation.
        self.assertNotIn('"median"', json.dumps(self.get(prep_id)))

    def test_facts_only(self) -> None:
        prep_id = self.prep()
        self.create(prep_id, opponents=twelve_sheets())
        got = self.field(preparation_id=prep_id)
        self.assertEqual({k for s in STATS for k in got[s]}, {"min", "median", "max", "count"})

    def test_missing_values_do_not_count_as_zero(self) -> None:
        prep_id = self.prep()
        self.create(prep_id, opponents=[sheet(600), sheet(701), sheet(), sheet(stats={"speed": 1000, "guts": None})])
        got = self.field(preparation_id=prep_id)
        self.assertEqual(got["guts"], {"min": 600, "median": 650.5, "max": 701, "count": 2})
        self.assertEqual(got["speed"], {"min": 1000, "median": 1000, "max": 1000, "count": 1})
        self.assertIsNone(got["power"])
        self.assertEqual((got["count"], got["without_stats"]), (3, 1))   # la fiche sans aucune stat ne compte pas

    def test_debuffers_on_request(self) -> None:
        prep_id = self.prep()
        self.create(prep_id, opponents=twelve_sheets())
        got = self.field(preparation_id=prep_id, include_debuffers=True)
        self.assertEqual((got["count"], got["guts"]["min"], got["guts"]["max"]), (12, 100, 1500))
        self.assertEqual((got["bias"], got["by_role_excluded"]),
                         ("fiches ouvertes par le joueur ; débuffeuses comprises", {}))

    def test_across_preparations_for_a_target(self) -> None:
        first, second = self.prep("Coupe A"), self.prep("Coupe B", surface="turf", distance=2400)
        other = self.prep("Coupe C", surface="dirt", distance=2000)
        for prep_id, guts in ((first, 500), (second, 900), (other, 100)):
            self.create(prep_id, opponents=[sheet(guts)])
        got = self.field(target={"surface": "turf", "distance_category": "medium"})
        self.assertEqual((got["count"], got["guts"]["min"], got["guts"]["max"]), (2, 500, 900))
        self.assertEqual(got["from"], "2 préparations : Gazon, Medium")
        self.assertEqual({(p["id"], p["title"], p["distance"], p["count"]) for p in got["preparations"]},
                         {(first, "Coupe A", 2000, 1), (second, "Coupe B", 2400, 1)})
        self.assertEqual(got["bias"], BIAS)
        with self.assertRaisesRegex(ToolError, "surface"):
            self.field(target={"distance_category": "medium"})
        with self.assertRaisesRegex(ToolError, "preparation_id ou target"):
            self.field()
        with self.assertRaisesRegex(ToolError, "preparation_id ou target"):
            self.field(preparation_id=first, target={"surface": "turf", "distance_category": "medium"})

    def test_no_sheet_at_all(self) -> None:
        prep_id = self.prep()
        run_id = self.run_of(prep_id)
        self.assertIsNone(self.tool("run_compare", {"run_id": run_id})["opponents"])
        self.assertIsNone(self.get(f"run:{run_id}")["opponents"])
        got = self.field(preparation_id=prep_id)
        self.assertEqual((got["count"], got["guts"], got["last_entry_date"]), (0, None, None))

    def test_run_falls_back_on_the_same_kind_of_race_and_says_so(self) -> None:
        near = self.prep("Coupe proche", surface="turf", distance=2400)
        latest = self.prep("Coupe récente", surface="turf", distance=2200)
        self.create(near, date="2026-11-01", opponents=[sheet(500)])
        self.create(latest, date="2026-12-02", opponents=[sheet(800)])
        self.create(self.prep("Terre", surface="dirt", distance=2000), date="2026-12-09", opponents=[sheet(100)])
        self.create(self.prep("Mile", surface="turf", distance=1600), date="2026-12-09", opponents=[sheet(100)])
        run_id = self.run_of(self.prep("Nouvelle"))
        got = self.tool("run_compare", {"run_id": run_id})["opponents"]
        self.assertEqual((got["from"], got["same_preparation"], got["guts"]["median"], got["preparation_id"]),
                         ("Coupe récente, 2200 m", False, 800, latest))
        self.assertEqual(got["note"], "autre préparation, autre distance : ordre de grandeur seulement")
        self.assertLessEqual(len(json.dumps(got, ensure_ascii=False)), 620)
        same = self.run_of(self.prep("Même distance", surface="turf", distance=2200))
        self.assertEqual(self.get(f"run:{same}")["opponents"]["note"], "autre préparation, même distance")
        # Cible inconnue : aucun rapprochement.
        blank = self.tool("prep_create", {"title": "Sans cible"})["preparation"]["id"]
        self.assertIsNone(self.get(f"run:{self.run_of(blank)}")["opponents"])

    def test_same_distance_comes_before_a_later_date(self) -> None:
        exact = self.prep("Même distance", surface="turf", distance=2000)
        self.create(exact, date="2026-10-01", opponents=[sheet(500)])
        self.create(self.prep("Plus récente", surface="turf", distance=2400), date="2026-12-09",
                    opponents=[sheet(800)])
        got = self.get(f"run:{self.run_of(self.prep('Nouvelle'))}")["opponents"]
        self.assertEqual((got["preparation_id"], got["note"]), (exact, "autre préparation, même distance"))

    def test_own_unusable_sheets_are_still_counted(self) -> None:
        prep_id = self.prep("Nouvelle")
        run_id = self.run_of(prep_id)
        self.create(prep_id, opponents=[sheet(100, role="debuffer"), sheet()])
        alone = self.get(f"run:{run_id}")["opponents"]
        self.assertEqual((alone["count"], alone["by_role_excluded"], alone["without_stats"]), (0, {"debuffer": 1}, 1))
        self.create(self.prep("Autre"), opponents=[sheet(700)])
        got = self.get(f"run:{run_id}")["opponents"]
        self.assertEqual((got["same_preparation"], got["count"], got["by_role_excluded"]), (False, 1, {"debuffer": 0}))
        self.assertEqual(got["own_unusable"], {"debuffer": 1, "without_stats": 1})

    def test_long_titles_stay_short(self) -> None:
        prep_id = self.prep("Coupe " + "longue " * 27)
        self.create(prep_id, opponents=twelve_sheets())
        got = self.field(preparation_id=prep_id)
        self.assertLessEqual(len(got["from"]), 70)
        self.assertTrue(got["from"].endswith("…, 2000 m"))


class FieldIsolationTest(RaceTestCase):
    def test_other_account_sheets_never_enter(self) -> None:
        self.create(self.prep(), opponents=twelve_sheets())
        target = {"surface": "turf", "distance_category": "medium"}
        mine = self.prep("À moi", account_id=self.other_id)
        cand = self.tool("prep_add", {"node": "candidate", "parent_id": mine, "fields": {"card_id": 900101}},
                         self.other_id)
        run = self.tool("prep_add", {"node": "run", "parent_id": cand["item"]["id"], "fields": {"kind": "build"}},
                        self.other_id)["item"]["id"]
        self.assertEqual(self.tool("opponent_stats", {"target": target}, self.other_id)["opponents"]["count"], 0)
        self.assertIsNone(self.tool("run_compare", {"run_id": run}, self.other_id)["opponents"])
        self.assertIsNone(self.get(f"run:{run}", self.other_id)["opponents"])
