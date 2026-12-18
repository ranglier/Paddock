"""Guide du connecteur : tout ce qu'il faut à Claude pour écrire est lisible par le connecteur lui-même."""

from __future__ import annotations

import unittest

from paddock.app import load_domains
from paddock.core import guide, toolkit


class GuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        load_domains()

    def test_no_reference_to_repository_files(self) -> None:
        # Essai de bout en bout : prep_add et prep_update renvoyaient à docs/fr/preparations.md, que Claude ne peut
        # pas lire ; il devinait la forme de keep_rule et des achats.
        for tool in toolkit.TOOLS.values():
            self.assertNotIn("docs/fr", tool.description, tool.name)
        for kind in toolkit.KINDS.values():
            self.assertNotIn("docs/fr", kind.description, kind.name)
            for text in kind.filters.values():
                self.assertNotIn("voir la documentation", text, kind.name)

    def test_domain_sections_are_published(self) -> None:
        text = guide.guide_text()
        self.assertIn("## Préparations : formats des champs", text)
        for word in ("skill_ids", "factor_group_id", "min_stars", "lender_id", "rank", "run:<id>"):
            self.assertIn(word, text)

    def test_section_registration(self) -> None:
        with self.assertRaises(ValueError):
            toolkit.register_guide_section("Préparations : formats des champs", "doublon")
