"""Faits de condition portés par chaque skill d'une run (achats, règle de conservation) : coût de base, condition brute,
drapeaux tirés de la condition. Aucun jugement."""

from __future__ import annotations

import json
from typing import Any
from unittest import mock

from paddock.core import db
from paddock.core.mcp import RESULT_MAX, _text_result
from paddock.prep import model
from tests.test_prep_support import PrepTestCase, account_export, custom_veteran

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
                      "random_point": ["phase_firsthalf_random"], "position_in_all_cases": True,
                      "other_runner_in_all_cases": False}})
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
        with mock.patch.object(model, "SKILL_FACTS_BUDGET", 400):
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
            {"skill_id": 290001, "name": "Front Push", "terms": ["order_rate<=50"],
             "in_all_cases": True},
            {"skill_id": 290007, "name": "Two Blocks", "terms": ["bashin_diff_behind<=1", "order==1"],
             "in_all_cases": True}])
        self.assertIn("Front Push (order_rate<=50)", fact["text"])
        self.assertIn("master.mdb", fact["source"])
        for word in ("fiable", "risqué", "attention"):
            self.assertNotIn(word, fact["text"].lower())

    def set_condition(self, skill_id: int, condition: str) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE ref_skill_conditions SET condition = ? WHERE skill_id = ?", (condition, skill_id))

    def test_position_in_one_branch_only_is_said(self) -> None:
        self.set_condition(290001, "order_rate<=50@is_lastspurt==1")
        run = self.change(keep_rule=[{"type": "skills_all", "skill_ids": [290001]}])
        flags = run["keep_rule"][0]["skills"][0]["flags"]
        self.assertEqual((flags["depends_on_position"], flags["position_in_all_cases"]), (["order_rate"], False))
        fact = next(f for f in run["deck_check"]["facts"] if f["code"] == "keep_position")
        self.assertFalse(fact["skills"][0]["in_all_cases"])
        self.assertIn("Front Push (dans un des cas : order_rate<=50)", fact["text"])

    def test_skill_without_active_condition_is_unknown(self) -> None:
        with db.transaction(self.db_path) as conn:
            conn.execute("UPDATE ref_skill_conditions SET retired_at = '2026-12-01T00:00:00Z' WHERE skill_id = 290001")
        skill = self.run_item()["purchases"][0]["skills"][0]
        self.assertEqual((skill["name"], skill["conditions"], skill["flags"]), ("Front Push", None, None))

    def test_run_with_every_attachment_fits_the_connector(self) -> None:
        long = "running_style==2&order_rate<=50&" * 8 + "phase==1"
        for skill_id in range(290001, 290008):
            self.set_condition(skill_id, long)
        many = range(7000, 7000 + model.ATTACHED_MAX - 2)
        self.import_roster(account_export([custom_veteran(i) for i in (5001, 5003, *many)]
                                          + [custom_veteran(5002, card_id=900201)]))
        for ident in many:
            self.tool("prep_attach_veteran", {"run_id": self.ids["run"], "veteran_id": ident, "note": "x" * 40})
        skills = [{"skill_id": s} for s in range(290001, 290008)]
        alternates = [{"lender_id": str(1000 + n), "lender_name": "Factice", "note": "n" * 200}
                      for n in range(model.ALTERNATES_MAX)]
        run = self.change(purchases=[{"category": f"c{n}", "skills": skills} for n in range(12)], reasons="r" * 4000,
                          parents={"borrowed": {"lender_id": "999", "alternates": alternates}})
        self.assertEqual(run["veterans_total"], model.ATTACHED_MAX)
        self.assertIsNotNone(run["skills_trimmed"])
        whole = self.get(f"run:{self.ids['run']}")
        self.assertLessEqual(len(_text_result(whole)["content"][0]["text"]), RESULT_MAX)
        self.assertIsNotNone(run["keep_rule"][2]["skills"][0]["flags"])   # la règle passe d'abord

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
