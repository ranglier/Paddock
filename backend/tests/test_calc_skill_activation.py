"""Chance d'activation des skills selon le Wit (formule ajustée sur les tableaux du Reference Document)."""

from __future__ import annotations

import json
import unittest

from paddock.calc import activation, tools  # noqa: F401  (enregistre l'outil)
from paddock.core import db, toolkit
from paddock.core.toolkit import ToolContext, ToolError
from tests.support import DbTestCase

# Tableau « Recovery Consistency » du Reference Document (version du 14 novembre 2025, onglets Strategy et
# Mechanics) : pourcentage de chance que k récupérations dorées sur n partent, selon le Wit. Valeurs recopiées
# telles quelles (arrondies au dixième par le document) ; (k, n) -> {Wit: pourcentage}.
RECOVERY_CONSISTENCY = {
    (1, 1): {300: 70.0, 500: 82.0, 800: 88.8},
    (1, 2): {300: 91.0, 600: 97.8},
    (2, 2): {400: 60.1, 800: 78.9},
    (2, 3): {500: 91.4, 700: 95.4},
    (3, 3): {300: 34.4, 600: 61.4, 800: 70.0},
    (3, 4): {400: 78.0},
    (4, 4): {500: 45.2, 800: 62.2},
    (4, 5): {300: 52.8, 700: 87.3},
}
# Tableau « Skill Proc » de la section Stats (onglet Mechanics) : Wit -> pourcentage.
SKILL_PROC = {200: 55.0, 300: 70.0, 400: 77.5, 500: 82.0, 600: 85.0, 700: 87.0}
# Écart maximal publié par l'étude du recoupement (54 valeurs) : 0,16 point.
TOLERANCE_POINTS = 0.17


class SingleSkillTest(unittest.TestCase):
    def test_formula(self) -> None:
        self.assertAlmostEqual(activation.skill_activation(300)["value"], 0.7)
        self.assertAlmostEqual(activation.skill_activation(900)["value"], 0.9)
        self.assertAlmostEqual(activation.skill_activation(850)["value"], 1 - 90 / 850, places=6)

    def test_skill_proc_table(self) -> None:
        for wit, percent in SKILL_PROC.items():
            with self.subTest(wit=wit):
                self.assertAlmostEqual(activation.skill_activation(wit)["value"] * 100, percent,
                                       delta=TOLERANCE_POINTS)

    def test_floor(self) -> None:
        low = activation.skill_activation(50)
        self.assertAlmostEqual(low["value"], 0.2)
        self.assertTrue(low["detail"]["floor_applied"])
        self.assertTrue(low["warnings"])
        self.assertAlmostEqual(activation.skill_activation(1)["value"], 0.2)
        self.assertAlmostEqual(activation.skill_activation(112)["value"], 0.2)
        self.assertFalse(activation.skill_activation(113)["detail"]["floor_applied"])
        self.assertGreater(activation.skill_activation(113)["value"], 0.2)

    def test_result_shape(self) -> None:
        result = activation.skill_activation(600)
        json.dumps(result)
        self.assertEqual(result["status"], "heuristic")
        self.assertIn("90", result["formula"])
        self.assertEqual(result["source"]["section"], "Stats")
        self.assertIn("Recovery Consistency", json.dumps(result["source"]))
        limits = " ".join(result["limits"])
        for word in ("condition", "vert", "unique", "style", "vérifié en jeu"):
            self.assertIn(word, limits)
        self.assertEqual(result["warnings"], [])

    def test_outside_table_range_warns(self) -> None:
        self.assertTrue(activation.skill_activation(1100)["warnings"])
        self.assertFalse(activation.skill_activation(800)["warnings"])


class SeveralSkillsTest(unittest.TestCase):
    def test_recovery_consistency_table(self) -> None:
        for (k, n), values in RECOVERY_CONSISTENCY.items():
            for wit, percent in values.items():
                with self.subTest(k=k, n=n, wit=wit):
                    result = activation.skill_activation(wit, count=n, min_count=k)
                    self.assertAlmostEqual(result["value"] * 100, percent, delta=TOLERANCE_POINTS)

    def test_all_by_default(self) -> None:
        result = activation.skill_activation(850, count=3)
        self.assertAlmostEqual(result["value"], (1 - 90 / 850) ** 3, places=6)
        self.assertAlmostEqual(result["detail"]["all"], result["value"])
        self.assertEqual(result["detail"]["min_count"], 3)

    def test_distribution(self) -> None:
        detail = activation.skill_activation(500, count=4)["detail"]
        distribution = detail["distribution"]
        self.assertEqual([row["count"] for row in distribution], [0, 1, 2, 3, 4])
        self.assertAlmostEqual(sum(row["probability"] for row in distribution), 1.0, places=5)
        self.assertAlmostEqual(distribution[4]["probability"], 0.82 ** 4, places=6)
        self.assertAlmostEqual(distribution[0]["probability"], 0.18 ** 4, places=6)
        at_least = detail["at_least"]
        self.assertEqual([row["count"] for row in at_least], [0, 1, 2, 3, 4])
        self.assertAlmostEqual(at_least[0]["probability"], 1.0)
        self.assertAlmostEqual(at_least[1]["probability"], 1 - 0.18 ** 4, places=6)
        self.assertAlmostEqual(detail["expected"], 4 * 0.82, places=6)

    def test_six_skills(self) -> None:
        result = activation.skill_activation(1200, count=6, min_count=5)
        self.assertEqual(len(result["detail"]["distribution"]), 7)
        self.assertLess(result["value"], 1)


class InvalidArgumentsTest(unittest.TestCase):
    def test_wit(self) -> None:
        for wit in (0, -5, 2501, 850.5, "x", None, True, float("nan")):
            with self.subTest(wit=wit), self.assertRaises(ValueError):
                activation.skill_activation(wit)
        self.assertAlmostEqual(activation.skill_activation("400")["value"], 0.775)
        self.assertAlmostEqual(activation.skill_activation(400.0)["value"], 0.775)

    def test_count(self) -> None:
        for count in (0, 7, -1, 2.5, "deux", True):
            with self.subTest(count=count), self.assertRaises(ValueError):
                activation.skill_activation(600, count=count)

    def test_min_count(self) -> None:
        for min_count in (0, 4, -1, 1.5, "x"):
            with self.subTest(min_count=min_count), self.assertRaises(ValueError):
                activation.skill_activation(600, count=3, min_count=min_count)


class CalcToolActivationTest(DbTestCase):
    def call(self, args: dict) -> dict:
        with db.transaction(self.db_path, write=False) as conn:
            result = toolkit.TOOLS["calc"].handler(ToolContext(conn, self.account_id), args)
        json.dumps(result)
        return result

    def test_tool(self) -> None:
        result = self.call({"name": "skill_activation", "args": {"wit": 850, "count": 3}})
        self.assertEqual(result["name"], "skill_activation")
        self.assertAlmostEqual(result["value"], (1 - 90 / 850) ** 3, places=6)
        result = self.call({"name": "skill_activation", "args": {"wit": 300, "count": 2, "min_count": 1}})
        self.assertAlmostEqual(result["value"], 0.91, places=6)

    def test_catalog_and_errors(self) -> None:
        names = {row["name"]: row for row in self.call({"name": "list"})["calculations"]}
        self.assertEqual(names["skill_activation"]["status"], "heuristic")
        with self.assertRaises(ToolError):
            self.call({"name": "skill_activation", "args": {}})
        with self.assertRaises(ToolError):
            self.call({"name": "skill_activation", "args": {"wit": 600, "count": 9}})


if __name__ == "__main__":
    unittest.main()
