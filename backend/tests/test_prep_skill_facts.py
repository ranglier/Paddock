"""Faits de condition portés par chaque skill d'une run (achats, règle de conservation) : coût de base, condition brute,
drapeaux tirés de la condition. Aucun jugement."""

from __future__ import annotations

import json
from typing import Any
from unittest import mock

from paddock.core.mcp import RESULT_MAX
from paddock.prep import model
from tests.test_prep_support import PrepTestCase

POSITION_CONDITION = "running_style==2&phase_firsthalf_random==2&order_rate<=50"


class SkillFactsTest(PrepTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.ids = self.build_tree()

    def run_item(self) -> dict[str, Any]:
        return self.get(f"run:{self.ids['run']}")["item"]

    def change(self, **changes: Any) -> dict[str, Any]:
        self.tool("prep_update", {"node": "run", "id": self.ids["run"], "base_revision": self.run_item()["revision"],
                                  "changes": changes})
        return self.run_item()

    def test_purchases_carry_cost_condition_and_flags(self) -> None:
        run = self.run_item()
        front, mile = run["purchases"][0]["skills"]
        self.assertEqual(front, {
            "skill_id": 290001, "name": "Front Push", "note": "si l'indice tombe", "need_skill_point": 180,
            "conditions": [{"precondition": None, "condition": POSITION_CONDITION}],
            "flags": {"depends_on_position": ["order_rate"], "depends_on_other_runner": [],
                      "random_point": ["phase_firsthalf_random"]}})
        self.assertEqual((mile["need_skill_point"], mile["flags"]["depends_on_position"]), (110, []))
        self.assertIsNone(run["skills_trimmed"])

    def test_keep_rule_skills_carry_the_same_facts(self) -> None:
        run = self.change(keep_rule=[{"type": "skills_all", "skill_ids": [290007]},
                                     {"type": "skills_count", "skill_ids": [290001, 290005], "min": 1}])
        behind = run["keep_rule"][0]["skills"][0]
        self.assertEqual(behind["flags"]["depends_on_position"], ["bashin_diff_behind", "order"])
        self.assertEqual(behind["flags"]["depends_on_other_runner"], ["bashin_diff_behind"])
        self.assertEqual(run["keep_rule"][1]["skills"][0]["conditions"][0]["condition"], POSITION_CONDITION)

    def test_skill_without_known_cost(self) -> None:
        run = self.change(purchases=[{"category": "a", "skills": [{"skill_id": 290007}]}])
        self.assertIsNone(run["purchases"][0]["skills"][0]["need_skill_point"])

    def test_preparation_get_stays_short_and_the_run_has_the_details(self) -> None:
        run = self.get(self.ids["prep"])["candidates"][0]["runs"][0]
        self.assertNotIn("conditions", run["purchases"][0]["skills"][0])
        self.assertNotIn("skills_trimmed", run)

    def test_details_are_bounded(self) -> None:
        with mock.patch.object(model, "SKILL_FACTS_BUDGET", 300):
            run = self.run_item()
        skills = [s for c in run["keep_rule"] for s in c.get("skills", [])]
        skills += [s for p in run["purchases"] for s in p["skills"]]
        self.assertIsNotNone(skills[0]["flags"])
        self.assertIsNone(skills[-1]["flags"])
        self.assertIsNone(skills[-1]["conditions"])
        self.assertIsNotNone(skills[-1]["need_skill_point"])      # le coût reste
        self.assertIn("kind skill", run["skills_trimmed"])

    def test_loaded_run_fits_the_connector(self) -> None:
        skills = [{"skill_id": s} for s in range(290001, 290008)]
        run = self.change(purchases=[{"category": f"c{n}", "skills": skills} for n in range(12)])
        self.assertLess(len(json.dumps(run, ensure_ascii=False)), RESULT_MAX // 2)

    def test_deck_check_lists_keep_rule_skills_that_depend_on_position(self) -> None:
        run = self.change(keep_rule=[{"type": "skills_all", "skill_ids": [290001, 290003]},
                                     {"type": "skills_count", "skill_ids": [290007], "min": 1}])
        fact = next(f for f in run["deck_check"]["facts"] if f["code"] == "keep_position")
        self.assertEqual(fact["level"], "info")
        self.assertEqual(fact["skills"], [
            {"skill_id": 290001, "name": "Front Push", "terms": ["order_rate<=50"]},
            {"skill_id": 290007, "name": "Two Blocks", "terms": ["bashin_diff_behind<=1", "order==1"]}])
        self.assertIn("Front Push (order_rate<=50)", fact["text"])
        self.assertIn("master.mdb", fact["source"])
        for word in ("fiable", "risqué", "attention"):
            self.assertNotIn(word, fact["text"].lower())

    def test_no_position_fact_without_such_skill(self) -> None:
        run = self.change(keep_rule=[{"type": "skills_all", "skill_ids": [290003]}])
        self.assertNotIn("keep_position", [f["code"] for f in run["deck_check"]["facts"]])


class WithoutReferenceTest(PrepTestCase):
    with_reference = False

    def test_unknown_is_said_not_guessed(self) -> None:
        prep_id = self.tool("prep_create", {"title": "t"})["preparation"]["id"]
        cand = self.tool("prep_add", {"node": "candidate", "parent_id": prep_id, "fields": {"card_id": 111}})["item"]
        run = self.tool("prep_add", {"node": "run", "parent_id": cand["id"], "fields": {
            "kind": "build", "purchases": [{"category": "a", "skills": [{"skill_id": 123}]}]}})["item"]
        self.assertEqual(run["purchases"][0]["skills"][0], {
            "skill_id": 123, "name": None, "note": "", "need_skill_point": None, "conditions": None, "flags": None})
