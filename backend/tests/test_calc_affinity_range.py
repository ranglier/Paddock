"""Affinité avec des éléments inconnus (parent emprunté) : fourchette, paliers sûrs et incertains.

Référentiel factice repris de test_calc_affinity ; aucune donnée du jeu.
"""

from __future__ import annotations

import json
import unittest

from paddock.calc import affinity
from tests.test_calc_affinity import G1, MEMBERS, POINTS, REF, parent

GROUPS = len(set(G1.values()))   # 3 groupes de course G1 dans le référentiel factice


def unknown_parent(chara, wins=None, grandparents=((None, None), (None, None))):
    return {"chara_id": chara, "wins": None if wins is None else list(wins),
            "grandparents": [{"chara_id": c, "wins": None if w is None else list(w)} for c, w in grandparents]}


class AffinityRangeTest(unittest.TestCase):
    def test_all_known_equals_exact_calculation(self) -> None:
        p1 = parent(12, wins=[501, 503], grandparents=[(13, [502]), (14, [504])])
        p2 = parent(13, wins=[502, 504], grandparents=[(14, [503]), (15, [])])
        exact = affinity.affinity(11, p1, p2, **REF)
        ranged = affinity.affinity_range(11, p1, p2, **REF)
        self.assertTrue(ranged["detail"]["exact"])
        self.assertEqual(ranged["value"], exact["value"])
        self.assertEqual((ranged["detail"]["total_min"], ranged["detail"]["total_max"]),
                         (exact["value"], exact["value"]))
        self.assertEqual(ranged["detail"]["rank"], exact["detail"]["rank"])
        self.assertEqual(ranged["detail"]["unknown"], [])
        self.assertEqual(ranged["status"], "verified_in_game")

    def test_unknown_wins_give_a_range_never_a_value(self) -> None:
        p1 = parent(12, wins=[501, 503], grandparents=[(13, [502]), (14, [504])])
        p2 = unknown_parent(13, wins=None, grandparents=((14, None), (15, None)))
        result = affinity.affinity_range(11, p1, p2, **REF)
        detail = result["detail"]
        self.assertIsNone(result["value"])
        self.assertFalse(detail["exact"])
        # Connu : paires 17 + 12 + 10, triplets 10 + 7 + 2 + 2, liens du parent 1 : 501/502 (groupe 50) commun avec
        # son grand-parent 13 -> 3 points ; 504 du grand-parent 14 non gagné par le parent 1 -> 0.
        known = 17 + 12 + 10 + 10 + 7 + 2 + 2 + 3
        self.assertEqual(detail["total_min"], known)
        # Inconnu : parent 1 - parent 2 au plus 2 groupes (ceux du parent 1) ; parent 2 - grands-parents au plus tous
        # les groupes G1 du référentiel chacun.
        self.assertEqual(detail["total_max"], known + 3 * 2 + 2 * 3 * GROUPS)
        self.assertEqual(detail["rank_certain"], 2)
        self.assertEqual(detail["rank_possible_max"], 2)
        self.assertFalse(detail["rank_uncertain"])
        self.assertIn("parent2.wins", detail["unknown"])
        links = {tuple(link["between"]): link for link in detail["g1_links"]}
        self.assertIsNone(links[("parent1", "parent2")]["common_g1"])
        self.assertEqual((links[("parent1", "parent2")]["points_min"], links[("parent1", "parent2")]["points_max"]),
                         (0, 6))
        self.assertTrue(any("fourchette" in text.lower() for text in result["limits"]))
        json.dumps(result)

    def test_uncertain_rank_is_reported(self) -> None:
        ranks = [{"rank": 1, "min": 0, "max": 50}, {"rank": 2, "min": 51, "max": 60},
                 {"rank": 3, "min": 61, "max": 9999}]
        p1 = parent(12, wins=[501], grandparents=[(13, []), (14, [])])
        p2 = unknown_parent(13, wins=None, grandparents=((14, []), (15, [])))
        result = affinity.affinity_range(11, p1, p2, relation_points=POINTS, relation_members=MEMBERS,
                                         g1_groups=G1, ranks=ranks)
        detail = result["detail"]
        self.assertEqual(detail["total_min"], 60)
        self.assertEqual(detail["rank_certain"], 2)
        self.assertEqual(detail["rank_possible_max"], 3)
        self.assertTrue(detail["rank_uncertain"])
        self.assertEqual(detail["symbol_certain"], "cercle")

    def test_unknown_grandparent_bounds_triple(self) -> None:
        p1 = parent(12, wins=[], grandparents=[(13, []), (14, [])])
        p2 = unknown_parent(13, wins=[], grandparents=((None, None), (15, [])))
        result = affinity.affinity_range(11, p1, p2, **REF)
        triples = {tuple(t["between"]): t for t in result["detail"]["triples"]}
        unknown = triples[("trainee", "parent2", "parent2.grandparent1")]
        # Triplet (11, 13, x), x ni 11 ni 13 : au mieux x = 12 (groupe 1 commun) -> 10.
        self.assertEqual((unknown["points_min"], unknown["points_max"]), (0, 10))
        self.assertIsNone(result["detail"]["charas"]["parent2.grandparent1"])
        # Victoires du parent 2 connues (aucune) : son lien avec le grand-parent inconnu reste nul.
        links = {tuple(link["between"]): link for link in result["detail"]["g1_links"]}
        self.assertEqual(links[("parent2", "parent2.grandparent1")]["points"], 0)

    def test_missing_grandparent_of_owned_parent_keeps_former_rule(self) -> None:
        p1 = parent(12, wins=[], grandparents=[(13, [])])
        p2 = parent(13, wins=[], grandparents=[(14, []), (15, [])])
        exact = affinity.affinity(11, p1, p2, **REF)
        ranged = affinity.affinity_range(11, p1, p2, **REF)
        self.assertEqual(ranged["value"], exact["value"])
        self.assertTrue(any("absent" in w for w in ranged["warnings"]))


if __name__ == "__main__":
    unittest.main()
