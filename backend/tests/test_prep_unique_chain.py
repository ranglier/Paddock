"""Chaîne de l'unique : skills exigés par la condition de l'unique face aux skills prévus par la run. Noms inventés."""

from __future__ import annotations

import json
from typing import Any

from paddock.brief import tools as brief_tools  # noqa: F401  (déclare cm_brief)
from paddock.core import db
from paddock.core.toolkit import NotFound
from paddock.prep import common, unique_chain
from paddock.ref.importer import import_master
from tests.test_prep_support import PrepTestCase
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
        self.assertEqual((chain["unique"], chain["counter"], chain["needs"], chain["planned"], chain["spare"]),
                         ("Fake Miracle", "activate_count_heal", 3, 3, 0))
        self.assertEqual(chain["counted_skills"], [
            {"skill_id": FRONT_HALF, "name": "Calm Front Half", "position_dependent": True},
            {"skill_id": RANDOM, "name": "Random Breather", "position_dependent": False},
            {"skill_id": CORNER, "name": "Corner Breather", "position_dependent": False}])
        self.assertEqual(chain["position_dependent"], ["Calm Front Half"])
        self.assertEqual((chain["wit_only_chance"], chain["wit_used"], chain["status"], chain["ignores"]),
                         (0.774, 1100, "heuristique", "position"))
        self.assertEqual(chain["conditions"], ["activate_count_heal>=3&distance_rate>=50"])
        self.assertIn("récupération", chain["rule"])
        for key in ("unverified", "unparsed", "other_needs", "in_all_cases"):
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

    def test_mixed_skill_is_counted_and_announced(self) -> None:
        chain = self.plan([RANDOM, MIXED, OTHERS])
        self.assertEqual(chain["planned"], 3)
        self.assertEqual(chain["counted_skills"][1], {
            "skill_id": MIXED, "name": "Swift Breather", "position_dependent": True, "position_in_all_cases": False,
            "unverified": True})
        self.assertIn("Swift Breather", chain["unverified"])
        self.assertIn("Shared Breather", chain["unverified"])
        self.assertNotIn("Random Breather", chain["unverified"])

    def test_stamina_drain_is_not_a_recovery(self) -> None:
        self.assertEqual(self.plan([DRAIN, RANDOM])["planned"], 1)

    def test_position_unknown_without_readable_condition(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("DELETE FROM ref_skill_conditions WHERE skill_id = ?", (RANDOM,))
        self.assertIsNone(self.plan([RANDOM])["counted_skills"][0]["position_dependent"])

    def test_two_levels_of_one_skill_count_once(self) -> None:
        chain = self.plan([CORNER], [HEAL_UP, RANDOM])
        self.assertEqual([s["skill_id"] for s in chain["counted_skills"]], [HEAL_UP, RANDOM])

    def test_at_least_n_list_is_announced(self) -> None:
        rule = [{"type": "skills_count", "skill_ids": [FRONT_HALF, RANDOM, CORNER], "min": 1}]
        chain = self.plan([], keep_rule=rule)
        self.assertEqual(chain["planned"], 3)
        self.assertIn("au moins", chain["unverified"])
        self.assertNotIn("unverified", self.plan([], [FRONT_HALF, RANDOM, CORNER], keep_rule=rule))

    def test_other_counter_has_no_planned_number(self) -> None:
        self.reference(chain_master("activate_count_middle>=2&order==1"))
        chain = self.plan([RANDOM])
        self.assertEqual((chain["counter"], chain["needs"], chain["planned"], chain["spare"]),
                         ("activate_count_middle", 2, None, None))
        self.assertEqual((chain["counted_skills"], chain["wit_only_chance"]), ([], None))
        self.assertIn("activate_count_middle", chain["unverified"])

    def test_several_requirements_and_a_way_without(self) -> None:
        self.reference(chain_master("activate_count_heal>=3&activate_count_start>=1", "order==1"))
        chain = self.plan([RANDOM])
        self.assertEqual((chain["needs"], chain["other_needs"], chain["in_all_cases"]),
                         (3, ["activate_count_start>=1"], False))

    def test_unreadable_condition_stays_raw(self) -> None:
        self.reference(chain_master("activate_count_heal==2&order==1"))
        chain = self.plan([RANDOM])
        self.assertEqual((chain["counter"], chain["needs"], chain["planned"]), (None, None, None))
        self.assertEqual(chain["unparsed"], ["activate_count_heal==2"])

    def test_nothing_when_the_unique_counts_nothing(self) -> None:
        self.reference(chain_master("order==1"))
        self.assertIsNone(self.plan([RANDOM]))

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
                         (2, [self.ids["run"], self.ids["parent_run"]]))
        item = section["items"][0]
        self.assertEqual((item["preparation_id"], item["label"], item["card_id"]),
                         (self.ids["prep"], "principale", 900101))
        self.assertEqual((item["unique_chain"]["needs"], item["unique_chain"]["planned"]), (3, 3))
        self.assertNotIn("rule", item["unique_chain"])
        self.assertIn("récupération", section["rule"])
        self.assertLess(len(json.dumps(item["unique_chain"], ensure_ascii=False)), 560)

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
        many = [292000 + 10 * n for n in range(40)]
        data["skill_data"] += [_skill(s, 1, "order==1", [(HEAL, 150, 1, 0)]) for s in many]
        data["text_data"] += [{"id": s, "category": 47, "index": s, "text": f"Breather {s}"} for s in many]
        self.reference(data)
        chain = self.plan(many)
        self.assertEqual((chain["planned"], len(chain["counted_skills"])), (40, unique_chain.SHOWN_MAX))
        self.assertLessEqual(len(chain["position_dependent"]), unique_chain.SHOWN_MAX)
        self.assertEqual(chain["position_dependent_total"], 40)
