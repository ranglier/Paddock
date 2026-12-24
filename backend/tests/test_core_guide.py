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

    def test_method_rules_are_served(self) -> None:
        text = guide.guide_text()
        rules = text.split("## Méthode de préparation", 1)[1].split("\n## ", 1)[0]
        self.assertLess(text.index("## Méthode de préparation"), text.index("## Familles de données"))
        for words in (("condition de l'unique", "chaque skill", "règle de conservation"),
                      ("deux sources datées", "cible de stat", "fiches adverses"),
                      ("CM Data", "début", "premières courses"),
                      ("risque relevé change la fiche", "pourquoi on l'accepte")):
            line = next((x for x in rules.splitlines() if words[0] in x), "")
            for word in words:
                self.assertIn(word, line)

    def test_method_rules_are_in_the_instructions(self) -> None:
        for words in (("condition de l'unique", "celle de chaque skill", "règle de conservation"),
                      ("deux sources datées",), ("CM Data", "début"), ("risque relevé change la fiche",)):
            found = [x for x in guide.INSTRUCTIONS.splitlines() if words[0] in x]
            self.assertEqual(len(found), 1, words[0])
            for word in words:
                self.assertIn(word, found[0])

    def test_unique_chain_format_is_published(self) -> None:
        text = guide.guide_text()
        for word in ("unique_chain", "spare", "wit_only_chance", "unverified", "unparsed"):
            self.assertIn(word, text)

    def test_section_registration(self) -> None:
        with self.assertRaises(ValueError):
            toolkit.register_guide_section("Préparations : formats des champs", "doublon")


class ParameterFormatTest(unittest.TestCase):
    """Formats qu'un Claude ne peut pas deviner : écrits dans le schéma de l'outil lui-même."""

    @classmethod
    def setUpClass(cls) -> None:
        load_domains()

    @staticmethod
    def prop(tool: str, *path: str) -> dict:
        node = toolkit.TOOLS[tool].input_schema
        for key in path:
            node = node["items"] if key == "[]" else node["properties"][key]
        return node

    def test_note_link_keys_say_which_identifier(self) -> None:
        for tool, path in (("note_create", ("links", "[]", "key")), ("notes_for", ("objects", "[]", "key")),
                           ("notes_to_review", ("context", "objects", "[]", "key"))):
            text = self.prop(tool, *path)["description"]
            for word in ("kind skill", "kind cm", "track_id", "general"):
                self.assertIn(word, text, tool)
        self.assertIn("kind cm", self.prop("notes_to_review", "context", "cm")["description"])

    def test_dates_and_styles_have_their_format(self) -> None:
        self.assertIn("AAAA-MM-JJ", self.prop("note_update", "source_date")["description"])
        for key in ("start_at", "end_at"):
            self.assertIn("AAAA-MM-JJ", self.prop("prep_create", "target", key)["description"])
        self.assertIn("front", self.prop("cm_brief", "target", "style")["description"])
