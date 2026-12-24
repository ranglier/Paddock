"""Chaîne de l'unique : skills exigés par la condition de l'unique face aux skills prévus par la run. Noms inventés."""

from __future__ import annotations

import json
from typing import Any

from paddock.brief import tools as brief_tools  # noqa: F401  (déclare cm_brief)
from paddock.core import db
from paddock.core.mcp import RESULT_MAX, _text_result
from paddock.core.toolkit import NotFound
from paddock.prep import common, model, unique_chain
from paddock.ref.importer import import_master
from tests.test_prep_support import PrepTestCase, account_export, custom_veteran
from tests.test_races_support import race_tools, twelve_sheets  # noqa: F401  (déclare les outils de course)
from tests.test_ref_fixtures import _skill, master_data, write_master

HEAL, SPEED = 9, 27
FRONT_HALF, RANDOM, CORNER, MIXED, DRAIN, HEAL_UP, OTHERS = 291010, 291020, 291030, 291040, 291050, 291031, 291060
NAMES = {FRONT_HALF: "Calm Front Half", RANDOM: "Random Breather", CORNER: "Corner Breather", MIXED: "Swift Breather",
         DRAIN: "Heavy Air", HEAL_UP: "Corner Breather Up", OTHERS: "Shared Breather"}


def chain_master(unique: str = "activate_count_heal>=3&distance_rate>=50", unique2: str = "") -> dict[str, Any]:
    data = master_data()
    skills = {s["id"]: s for s in data["skill_data"]}
    skills[190011]["condition_1"] = unique
    skills[190011]["condition_2"] = unique2
    new = [_skill(FRONT_HALF, 1, "phase==1&order_rate<=50", [(HEAL, 150, 1, 0)]),
           _skill(RANDOM, 1, "phase_random==1", [(HEAL, 150, 1, 0)]),
           _skill(CORNER, 1, "all_corner_random==1", [(HEAL, 150, 1, 0)]),
           _skill(HEAL_UP, 2, "all_corner_random==1", [(HEAL, 550, 1, 0)]),
           _skill(MIXED, 1, "phase_random==1@order==1", [(SPEED, 1500, 1, 0), (HEAL, 50, 1, 0)]),
           _skill(DRAIN, 1, "phase_random==2", [(HEAL, -100, 9, 18)]),
           _skill(OTHERS, 1, "phase_random==2", [(HEAL, 100, 9, 18)])]
    new[3]["grade_value"] = 200
    data["skill_data"] = [*skills.values(), *new]
    data["text_data"] += [{"id": 9000 + n, "category": 47, "index": i, "text": t}
                          for n, (i, t) in enumerate(NAMES.items())]
    return data


class ChainTestCase(PrepTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.reference(chain_master())
        self.ids = self.build_tree()

    def reference(self, data: dict[str, Any]) -> None:
        import_master(self.db_path, write_master(self.data_dir / "master.mdb", data))

    def plan(self, keep: list[int], buy: list[int] | None = None, wit: int | None = 1100,
             **changes: Any) -> dict[str, Any]:
        run = self.get(f"run:{self.ids['run']}")["item"]
        return self.tool("prep_update", {"node": "run", "id": run["id"], "base_revision": run["revision"], "changes": {
            "keep_rule": [{"type": "skills_all", "skill_ids": keep}] if keep else [],
            "purchases": [{"category": "heal", "skills": [{"skill_id": s} for s in buy]}] if buy else [],
            "stat_targets": {} if wit is None else {"wiz": wit}, **changes}})["item"]["unique_chain"]


class UniqueChainTest(ChainTestCase):
    def test_three_recoveries_one_position_dependent(self) -> None:
        chain = self.plan([FRONT_HALF, RANDOM], [CORNER, RANDOM, 290003])
        self.assertEqual((chain["unique"], chain["counter"], chain["needs"], chain["planned"], chain["planned_max"],
                          chain["spare"]), ("Fake Miracle", "activate_count_heal", 3, 3, 3, 0))
        self.assertEqual(chain["counted_skills"], [
            {"skill_id": FRONT_HALF, "name": "Calm Front Half", "position_dependent": True},
            {"skill_id": RANDOM, "name": "Random Breather", "position_dependent": False},
            {"skill_id": CORNER, "name": "Corner Breather", "position_dependent": False}])
        self.assertEqual((chain["position_dependent"], chain["counts"]), (["Calm Front Half"], {"position": 1}))
        self.assertEqual((chain["wit_only_chance"], chain["wit_used"], chain["ignores"]), (0.774, 1100, "position"))
        self.assertEqual(chain["status"], {"counts": "données du jeu", "wit_only_chance": "heuristique"})
        self.assertEqual(chain["conditions"], ["activate_count_heal>=3&distance_rate>=50"])
        self.assertIn("récupération", chain["rule"])
        for key in ("unverified", "unparsed", "other_counters", "needs_by_case", "in_all_cases"):
            self.assertNotIn(key, chain)

    def test_fewer_or_more_than_needed(self) -> None:
        chain = self.plan([RANDOM])
        self.assertEqual((chain["planned"], chain["spare"], chain["wit_only_chance"]), (1, -2, None))
        chain = self.plan([FRONT_HALF, RANDOM, CORNER, MIXED])
        self.assertEqual((chain["planned"], chain["spare"], chain["wit_only_chance"]), (4, 1, 0.774))

    def test_no_wit_target(self) -> None:
        for wit in (None, 0):
            chain = self.plan([FRONT_HALF, RANDOM, CORNER], wit=wit)
            self.assertEqual((chain["wit_only_chance"], chain["wit_used"]), (None, wit))

    # --- Liste « au moins n » : seul ce que la règle impose est prévu d'office

    def choice(self, ids: list[int], minimum: int, sure: list[int] | None = None,
               buy: list[int] | None = None) -> dict[str, Any]:
        rule = [{"type": "skills_count", "skill_ids": ids, "min": minimum}]
        if sure:
            rule.append({"type": "skills_all", "skill_ids": sure})
        return self.plan([], buy, keep_rule=rule)

    def test_choice_list_guarantees_only_its_minimum(self) -> None:
        chain = self.choice([FRONT_HALF, RANDOM, CORNER], 1)
        self.assertEqual((chain["planned"], chain["planned_max"], chain["spare"], chain["wit_only_chance"]),
                         (1, 3, -2, None))
        self.assertTrue(all(s["choice"] for s in chain["counted_skills"]))

    def test_choice_list_with_purchases(self) -> None:
        chain = self.choice([FRONT_HALF, RANDOM, CORNER], 1, buy=[RANDOM, CORNER])
        self.assertEqual((chain["planned"], chain["planned_max"]), (2, 3))
        self.assertEqual([s["skill_id"] for s in chain["counted_skills"] if s.get("choice")], [FRONT_HALF])
        chain = self.choice([FRONT_HALF, RANDOM, CORNER], 1, buy=[FRONT_HALF, RANDOM, CORNER])
        self.assertEqual((chain["planned"], chain["planned_max"], chain["spare"]), (3, 3, 0))

    def test_choice_list_with_other_skills_or_levels(self) -> None:
        self.assertEqual(self.choice([RANDOM, 290003, 290005], 2)["planned"], 0)
        self.assertEqual(self.choice([RANDOM, CORNER, 290003], 2)["planned"], 1)
        # Deux niveaux d'un même skill : le plus haut remplit les deux places de la liste.
        self.assertEqual(self.choice([CORNER, HEAL_UP], 2)["planned"], 1)
        self.assertEqual(self.choice([CORNER, RANDOM], 1, sure=[HEAL_UP])["planned"], 1)

    def test_overlapping_choice_lists_are_not_added(self) -> None:
        def rule(*lists: list[int]) -> list[dict[str, Any]]:
            return [{"type": "skills_count", "skill_ids": ids, "min": 1} for ids in lists]
        self.assertEqual(self.plan([], keep_rule=rule([RANDOM, CORNER], [RANDOM, FRONT_HALF]))["planned"], 1)
        self.assertEqual(self.plan([], keep_rule=rule([RANDOM, CORNER], [FRONT_HALF, MIXED]))["planned"], 2)

    # --- Skills comptés

    def test_mixed_skill_is_counted_and_announced(self) -> None:
        chain = self.plan([RANDOM, MIXED, OTHERS])
        self.assertEqual(chain["planned"], 3)
        self.assertEqual(chain["counted_skills"][1], {
            "skill_id": MIXED, "name": "Swift Breather", "position_dependent": True, "position_in_all_cases": False,
            "unverified": True})
        self.assertEqual(chain["counts"], {"position_some_cases": 1, "unverified": 2})
        self.assertIn("Swift Breather", chain["unverified"])
        self.assertIn("Shared Breather", chain["unverified"])
        self.assertNotIn("Random Breather", chain["unverified"])

    def test_position_read_in_the_recovery_block_only(self) -> None:
        data = chain_master()
        data["skill_data"].append(_skill(291070, 1, "order==1", [(SPEED, 1500, 1, 0)], cond2="phase_random==1",
                                         effects2=[(HEAL, 150, 1, 0)]))
        data["text_data"].append({"id": 9900, "category": 47, "index": 291070, "text": "Two Step Breather"})
        self.reference(data)
        chain = self.plan([291070])
        self.assertFalse(chain["counted_skills"][0]["position_dependent"])
        self.assertEqual(chain["counts"], {"unverified": 1})

    def test_stamina_drain_is_not_a_recovery(self) -> None:
        self.assertEqual(self.plan([DRAIN, RANDOM])["planned"], 1)

    def test_position_unknown_without_readable_condition(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("DELETE FROM ref_skill_conditions WHERE skill_id = ?", (RANDOM,))
        chain = self.plan([RANDOM])
        self.assertIsNone(chain["counted_skills"][0]["position_dependent"])
        self.assertEqual(chain["counts"], {"position_unknown": 1})

    def test_two_levels_of_one_skill_count_once(self) -> None:
        chain = self.plan([CORNER], [HEAL_UP, RANDOM])
        self.assertEqual([s["skill_id"] for s in chain["counted_skills"]], [HEAL_UP, RANDOM])

    # --- Condition de l'unique

    def test_other_counter_has_no_planned_number(self) -> None:
        self.reference(chain_master("activate_count_middle>=2&order==1"))
        chain = self.plan([RANDOM])
        self.assertEqual((chain["counter"], chain["needs"], chain["planned"], chain["planned_max"], chain["spare"]),
                         ("activate_count_middle", 2, None, None, None))
        self.assertEqual((chain["counted_skills"], chain["wit_only_chance"]), ([], None))
        self.assertIn("activate_count_middle", chain["unverified"])

    def test_recoveries_first_among_several_counters(self) -> None:
        self.reference(chain_master("activate_count_start>=1&activate_count_heal>=3"))
        chain = self.plan([FRONT_HALF, RANDOM, CORNER])
        self.assertEqual((chain["counter"], chain["needs"], chain["planned"], chain["spare"]),
                         ("activate_count_heal", 3, 3, 0))
        self.assertEqual(chain["other_counters"], [{"counter": "activate_count_start", "needs": 1}])

    def test_alternative_branches_with_different_numbers(self) -> None:
        self.reference(chain_master("activate_count_heal>=3@activate_count_heal>=1&order==1"))
        chain = self.plan([RANDOM])
        self.assertEqual((chain["needs"], chain["needs_by_case"], chain["planned"], chain["spare"],
                          chain["wit_only_chance"]), (None, [3, 1], 1, None, None))

    def test_a_case_without_the_counter(self) -> None:
        self.reference(chain_master("activate_count_heal>=3", "order==1"))
        chain = self.plan([RANDOM])
        self.assertEqual((chain["needs"], chain["in_all_cases"], chain["spare"], chain["wit_only_chance"]),
                         (3, False, None, None))

    def test_counter_without_minimum_stays_raw(self) -> None:
        self.reference(chain_master("activate_count_heal==2&order==1"))
        chain = self.plan([RANDOM])
        self.assertEqual((chain["counter"], chain["needs"], chain["spare"]), ("activate_count_heal", None, None))
        self.assertEqual(chain["unparsed"], ["activate_count_heal==2"])

    def test_nothing_when_the_unique_counts_nothing(self) -> None:
        for blocks in (("order==1",), ("order==1", "is_activate_other_skill_detail==1"), ("terme illisible",)):
            self.reference(chain_master(*blocks))
            self.assertIsNone(self.plan([RANDOM]), blocks)

    def test_counter_read_with_unread_terms(self) -> None:
        self.reference(chain_master("activate_count_heal>=3&is_activate_other_skill_detail==1"))
        chain = self.plan([RANDOM])
        self.assertEqual((chain["needs"], chain["unparsed"]), (3, ["is_activate_other_skill_detail==1"]))

    def test_parent_run_has_no_chain(self) -> None:
        self.assertIsNone(self.get(f"run:{self.ids['parent_run']}")["item"]["unique_chain"])
        self.assertIsNone(self.tool("run_compare", {"run_id": self.ids["parent_run"]})["unique_chain"])

    def test_unknown_uma(self) -> None:
        with db.transaction(self.db_path, write=False) as conn:
            for card in (None, 1):
                self.assertIsNone(unique_chain.build(conn, common.Names(conn), card, [], [], {}))


class ChainOutputsTest(ChainTestCase):
    def test_run_compare(self) -> None:
        chain = self.plan([FRONT_HALF, RANDOM, CORNER])
        self.assertEqual(self.tool("run_compare", {"run_id": self.ids["run"]})["unique_chain"], chain)

    def test_brief_lists_the_runs_of_the_cm(self) -> None:
        self.plan([FRONT_HALF, RANDOM, CORNER])
        section = self.tool("cm_brief", {"cm_id": 22, "sections": ["unique_chains"]})["unique_chains"]
        self.assertEqual((section["total"], [i["run_id"] for i in section["items"]]),
                         (1, [self.ids["run"]]))
        item = section["items"][0]
        self.assertEqual((item["preparation_id"], item["label"], item["card_id"]),
                         (self.ids["prep"], "principale", 900101))
        self.assertEqual((item["unique_chain"]["needs"], item["unique_chain"]["planned"]), (3, 3))
        self.assertFalse({"rule", "status", "conditions"} & set(item["unique_chain"]))
        self.assertEqual(section["status"], unique_chain.STATUS)
        self.assertIn("récupération", section["rule"])
        self.assertLess(len(json.dumps(item["unique_chain"], ensure_ascii=False)), 600)

    def test_brief_skips_uniques_without_counter_and_free_targets(self) -> None:
        self.reference(chain_master("order==1"))
        args = {"sections": ["unique_chains"]}
        self.assertEqual(self.tool("cm_brief", {"cm_id": 22, **args})["unique_chains"]["total"], 0)
        free = self.tool("cm_brief", {"target": {"surface": "turf", "distance": 2000}, **args})["unique_chains"]
        self.assertEqual(free["total"], 0)
        self.assertIn("note", free)

    def test_other_account_sees_nothing(self) -> None:
        self.plan([FRONT_HALF, RANDOM, CORNER])
        out = self.tool("cm_brief", {"cm_id": 22, "sections": ["unique_chains"]}, self.other_id)
        self.assertEqual(out["unique_chains"]["total"], 0)
        with self.assertRaises(NotFound):
            self.tool("run_compare", {"run_id": self.ids["run"]}, self.other_id)
        with self.assertRaises(NotFound):
            self.get(f"run:{self.ids['run']}", self.other_id)

    def test_preparation_get_does_not_repeat_it(self) -> None:
        self.plan([FRONT_HALF])
        run = self.get(self.ids["prep"])["candidates"][0]["runs"][0]
        self.assertNotIn("unique_chain", run)

    def test_long_list_is_bounded(self) -> None:
        data = chain_master()
        many = [292000 + 10 * n for n in range(14)]
        data["skill_data"] += [_skill(s, 1, "order_rate<=50" if s >= many[12] else "phase_random==1",
                                      [(HEAL, 150, 1, 0)]) for s in many]
        data["text_data"] += [{"id": s, "category": 47, "index": s, "text": f"Breather {s}"} for s in many]
        self.reference(data)
        chain = self.plan(many)
        self.assertEqual((chain["planned"], len(chain["counted_skills"])), (14, unique_chain.SHOWN_MAX))
        # Compté sur la liste entière : les deux skills concernés sont au-delà des douze montrés.
        self.assertEqual(chain["counts"], {"position": 2})


class ChainWithOpponentsTest(ChainTestCase):
    """Le bloc opponents (relevés de course) et unique_chain servis ensemble, sous la limite du connecteur."""

    def opponents(self) -> None:
        self.tool("entry_create", {"preparation_id": self.ids["prep"], "date": "2026-12-01", "label": "manche 1",
                                   "source": "video", "opponents": twelve_sheets()})

    def both(self) -> list[dict[str, Any]]:
        """Réponses de get run et de run_compare (page par défaut)."""
        return [self.get(f"run:{self.ids['run']}"), self.tool("run_compare", {"run_id": self.ids["run"]})]

    def test_get_and_compare_serve_both_blocks(self) -> None:
        self.opponents()
        chain = self.plan([FRONT_HALF, RANDOM, CORNER])
        whole, compared = self.both()
        self.assertEqual((whole["item"]["unique_chain"], compared["unique_chain"]), (chain, chain))
        self.assertEqual(whole["opponents"], compared["opponents"])
        self.assertEqual((whole["opponents"]["count"], chain["needs"], chain["planned"]), (10, 3, 3))

    def test_loaded_run_with_both_blocks_fits_the_connector(self) -> None:
        self.opponents()
        data = chain_master()
        many = [292000 + 10 * n for n in range(20)]
        data["skill_data"] += [_skill(s, 1, "running_style==2&order_rate<=50&" * 8 + "phase==1",
                                      [(SPEED, 1500, 1, 0), (HEAL, 150, 1, 0)]) for s in many]
        data["text_data"] += [{"id": s, "category": 47, "index": s, "text": f"Very Long Breather Name {s}"}
                              for s in many]
        self.reference(data)
        veterans = range(7000, 7000 + model.ATTACHED_MAX - 2)
        self.import_roster(account_export([custom_veteran(i) for i in (5001, 5003, *veterans)]
                                          + [custom_veteran(5002, card_id=900201)]))
        for ident in veterans:
            self.tool("prep_attach_veteran", {"run_id": self.ids["run"], "veteran_id": ident, "note": "x" * 40})
        self.plan(many, many, reasons="r" * 4000)
        whole, compared = self.both()
        self.assertEqual(whole["item"]["unique_chain"]["planned"], 20)
        self.assertIsNotNone(whole["item"]["skills_trimmed"])
        for answer in (whole, compared):
            self.assertIsNotNone(answer["opponents"])
            self.assertLessEqual(len(_text_result(answer)["content"][0]["text"]), RESULT_MAX)
