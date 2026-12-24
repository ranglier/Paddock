"""Catégories de distance (prep/common.py) : source et statut (intégration C7)."""

from __future__ import annotations

import os
import re
import unittest
from pathlib import Path

from paddock.prep import common

REFDOC = os.environ.get("PADDOCK_TEST_REFDOC")


class DistanceCategoryTest(unittest.TestCase):
    def test_categories(self) -> None:
        cases = {1000: "sprint", 1400: "sprint", 1500: "mile", 1800: "mile", 2000: "medium", 2400: "medium",
                 2500: "long", 3600: "long"}
        for meters, expected in cases.items():
            with self.subTest(meters=meters):
                self.assertEqual(common.distance_category(meters), expected)

    def test_status_follows_the_source(self) -> None:
        documented = common.distance_category_source(1600)
        self.assertTrue(documented.startswith("déduite"))
        self.assertIn("document", documented)
        self.assertNotIn("heuristique", documented)
        for meters in (1150, 1300, 1700, 1900, 2100):
            with self.subTest(meters=meters):
                self.assertIn("heuristique", common.distance_category_source(meters))

    def test_the_cited_section_holds_the_distance(self) -> None:
        """Dans le document importé, « Team Trials Race Frequencies » ne contient qu'un lien : les distances sont dans
        les sections Sprint, Mile, Medium et Long du chapitre « New Player Info »."""
        for meters, section in ((1200, "Sprint"), (1600, "Mile"), (2000, "Medium"), (3000, "Long")):
            with self.subTest(meters=meters):
                source = common.distance_category_source(meters)
                self.assertIn(f"« New Player Info > {section} »", source)
                self.assertNotIn("Race Frequencies", source)
        for section in ("Sprint", "Mile", "Medium", "Long"):
            self.assertIn(f"« {section} »", common.DISTANCE_CATEGORY_SOURCE)
        self.assertNotIn("Race Frequencies", common.DISTANCE_CATEGORY_SOURCE)

    def test_documented_distances_agree_with_bounds(self) -> None:
        for meters, category in common.DOCUMENTED_DISTANCES.items():
            self.assertEqual(common.distance_category(meters), category, meters)


@unittest.skipUnless(REFDOC, "PADDOCK_TEST_REFDOC non défini")
class RealDocumentTest(unittest.TestCase):
    def test_documented_distances_match_the_document(self) -> None:
        text = Path(REFDOC).read_text(encoding="utf-8-sig")
        # Repère de position dans le texte brut (la première occurrence est la table des matières) : les distances
        # suivent, sous les titres Sprint, Mile, Medium et Long.
        start = text.rindex("Team Trials Race Frequencies")
        section = text[start:text.index("Other Qualities", start)]
        found: dict[int, str] = {}
        category = None
        for line in section.splitlines():
            line = line.strip()
            if line in ("Sprint", "Mile", "Medium", "Long", "Dirt"):
                category = None if line == "Dirt" else line.lower()
            match = re.fullmatch(r"(\d{4})m: [\d.]+%", line)
            if match and category:
                found[int(match.group(1))] = category
        self.assertEqual(found, common.DOCUMENTED_DISTANCES)


if __name__ == "__main__":
    unittest.main()
