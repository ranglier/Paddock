"""Règle de conservation (chaque type de condition) et outil run_compare."""

from __future__ import annotations

import json
import unittest

from paddock.core.toolkit import ToolError
from paddock.prep import rules
from tests.test_prep_support import PrepTestCase


def facts(**changes) -> dict:
    base = {"aptitudes": {"turf": "A", "medium": "S", "pace": "B"},
            "stats": {"speed": 1100, "stamina": 800, "power": 900, "guts": 400, "wiz": 600},
            "skills": {1, 2}, "factors": [{"group_id": 1, "stars": 2}, {"group_id": 11, "stars": 3}]}
    base.update(changes)
    return base


class RuleTest(unittest.TestCase):
    def check(self, condition: dict, data: dict) -> dict:
        return rules.evaluate(condition, data)

    def test_aptitude_min(self) -> None:
        cond = {"type": "aptitude_min", "aptitude": "medium", "min": "S"}
        self.assertEqual(self.check(cond, facts())["result"], "met")
        out = self.check({**cond, "aptitude": "pace", "min": "A"}, facts())
        self.assertEqual((out["result"], out["observed"], out["expected"]), ("not_met", "B", "A"))

    def test_stat_min(self) -> None:
        cond = {"type": "stat_min", "stat": "speed", "min": 1100}
        self.assertEqual(self.check(cond, facts())["result"], "met")
        out = self.check({**cond, "min": 1101}, facts())
        self.assertEqual((out["result"], out["observed"]), ("not_met", 1100))

    def test_skills_all(self) -> None:
        cond = {"type": "skills_all", "skill_ids": [1, 2]}
        self.assertEqual(self.check(cond, facts())["result"], "met")
        out = self.check({**cond, "skill_ids": [1, 3]}, facts())
        self.assertEqual((out["result"], out["observed"]), ("not_met", {"present": [1], "absent": [3]}))

    def test_skills_count(self) -> None:
        cond = {"type": "skills_count", "skill_ids": [1, 3, 4], "min": 1}
        out = self.check(cond, facts())
        self.assertEqual((out["result"], out["observed"]), ("met", {"count": 1, "present": [1]}))
        self.assertEqual(self.check({**cond, "min": 2}, facts())["result"], "not_met")

    def test_factor_min(self) -> None:
        cond = {"type": "factor_min", "factor_group_id": 11, "min_stars": 3}
        self.assertEqual(self.check(cond, facts())["result"], "met")
        out = self.check({**cond, "factor_group_id": 1}, facts())
        self.assertEqual((out["result"], out["observed"]), ("not_met", {"max_stars": 2}))
        unknown = self.check(cond, facts(factors=None))
        self.assertEqual((unknown["result"], unknown["observed"]), ("unknown", None))

    def test_missing_veteran_is_unknown(self) -> None:
        self.assertEqual(self.check({"type": "stat_min", "stat": "speed", "min": 1}, None)["result"], "unknown")

    def test_rule_satisfied(self) -> None:
        self.assertIsNone(rules.satisfied([]))
        self.assertTrue(rules.satisfied([{"result": "met"}]))
        self.assertFalse(rules.satisfied([{"result": "met"}, {"result": "not_met"}, {"result": "unknown"}]))
        self.assertIsNone(rules.satisfied([{"result": "met"}, {"result": "unknown"}]))


class RunCompareTest(PrepTestCase):
    def test_compare_attached_veterans(self) -> None:
        ids = self.build_tree()
        out = self.tool("run_compare", {"run_id": ids["run"]})
        self.assertEqual(out["run"]["preparation_id"], ids["prep"])
        self.assertEqual([s["skill_id"] for s in out["expected_skills"]], [290001, 290003, 290002])
        self.assertEqual(out["expected_skills"][0]["from"], ["purchases", "keep_rule"])
        items = out["veterans"]["items"]
        self.assertEqual([i["veteran_id"] for i in items], [5003, 5001])
        reserve, first = items
        self.assertEqual(reserve["stats"]["speed"], {"value": 1100, "target": 1200, "gap": -100})
        self.assertEqual(reserve["stats"]["stamina"], {"value": 800, "target": 800, "gap": 0})
        self.assertEqual(reserve["stats"]["power"], {"value": 900, "target": None, "gap": None})
        self.assertEqual([r["result"] for r in reserve["rule"]], ["met", "met", "met", "not_met", "not_met"])
        self.assertEqual([r["result"] for r in first["rule"]], ["not_met", "met", "met", "met", "met"])
        self.assertEqual(first["rule"][0]["observed"], "A")
        self.assertEqual(reserve["rule"][4]["observed"], {"max_stars": 1})
        self.assertFalse(reserve["rule_satisfied"])
        self.assertFalse(first["rule_satisfied"])
        self.assertEqual([s["skill_id"] for s in reserve["skills"]["present"]], [290001])
        self.assertEqual([s["skill_id"] for s in reserve["skills"]["absent"]], [290003, 290002])
        self.assertIn("Alpha Runner", reserve["veteran"]["name"])
        self.assertIn("veterans", out["freshness"])

    def test_facts_only_and_pagination(self) -> None:
        ids = self.build_tree()
        out = self.tool("run_compare", {"run_id": ids["run"], "offset": 1, "limit": 1})
        self.assertEqual(([i["veteran_id"] for i in out["veterans"]["items"]], out["veterans"]["total"]),
                         ([5001], 2))
        text = json.dumps(out)
        for word in ("best", '"score"', "ranking", "recommend"):
            self.assertNotIn(word, text)
        with self.assertRaisesRegex(ToolError, "introuvable"):
            self.tool("run_compare", {"run_id": 9999})
