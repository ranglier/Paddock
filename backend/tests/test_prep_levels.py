"""Niveaux d'un même skill : un skill attendu compte comme présent quand le vétéran en a un niveau supérieur."""

from __future__ import annotations

import unittest

from paddock.core import db
from paddock.prep import rules
from tests.support import DbTestCase


def facts(covers: dict[int, int]) -> dict:
    return {"aptitudes": {}, "stats": {}, "skills": set(covers.values()), "covers": covers, "factors": []}


class CoveringTest(DbTestCase):
    """Dans le jeu, les niveaux d'un skill partagent un group_id ; grade_value croît avec le niveau, et il est négatif
    pour la version à malus (relevé dans master.mdb, statut : vérifié sur les données)."""

    def setUp(self) -> None:
        super().setUp()
        rows = [(1001, 50, 217), (1002, 50, 262), (1003, 50, -262),   # simple, double, malus
                (2001, 60, 217), (2002, 60, 508),                      # blanc, doré
                (3001, 70, 217)]                                       # autre groupe
        with db.transaction(self.db_path) as conn:
            conn.execute("INSERT INTO ref_imports (id, source_sha256, source_size) VALUES (1, 'x', 0)")
            conn.executemany("INSERT INTO ref_skills (id, name, group_id, grade_value, import_id, updated_at) "
                             "VALUES (?, 'x', ?, ?, 1, '2026-01-01T00:00:00Z')", rows)

    def covering(self, held: set[int]) -> dict[int, int]:
        with db.transaction(self.db_path, write=False) as conn:
            return rules.covering(conn, held)

    def test_higher_level_covers_lower(self) -> None:
        self.assertEqual(self.covering({1002}), {1002: 1002, 1001: 1002})
        self.assertEqual(self.covering({2002}), {2002: 2002, 2001: 2002})

    def test_lower_level_does_not_cover_higher(self) -> None:
        self.assertEqual(self.covering({1001}), {1001: 1001})

    def test_penalty_version_covers_nothing_and_is_not_covered(self) -> None:
        self.assertEqual(self.covering({1003}), {1003: 1003})
        self.assertNotIn(1003, self.covering({1002}))

    def test_other_group_is_untouched(self) -> None:
        self.assertNotIn(3001, self.covering({1002, 2002}))

    def test_skill_unknown_to_reference_covers_itself(self) -> None:
        self.assertEqual(self.covering({9999}), {9999: 9999})


class EvaluateWithLevelsTest(unittest.TestCase):
    def test_skills_all_met_by_higher_level(self) -> None:
        out = rules.evaluate({"type": "skills_all", "skill_ids": [1001, 3001]},
                             facts({1001: 1002, 1002: 1002, 3001: 3001}))
        self.assertEqual(out["result"], "met")
        self.assertEqual(out["observed"], {"present": [1001, 3001], "absent": [], "held_as": {"1001": 1002}})

    def test_skills_count_counts_higher_level(self) -> None:
        out = rules.evaluate({"type": "skills_count", "skill_ids": [1001, 3001], "min": 1},
                             facts({1001: 1002, 1002: 1002}))
        self.assertEqual((out["result"], out["observed"]["count"]), ("met", 1))

    def test_facts_without_covers_keep_working(self) -> None:
        out = rules.evaluate({"type": "skills_all", "skill_ids": [1]},
                             {"aptitudes": {}, "stats": {}, "skills": {1}, "factors": []})
        self.assertEqual(out["observed"], {"present": [1], "absent": []})
