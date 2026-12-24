"""Entiers reçus par les outils (prep/common.py) : bornés à ce que la base sait garder."""

from __future__ import annotations

import unittest

from paddock.core.toolkit import ToolError
from paddock.prep import common


class IntegerTest(unittest.TestCase):
    def test_usual_values(self) -> None:
        for value, expected in ((5, 5), ("12", 12), (" -3 ", -3), (common.INTEGER_MAX, 2 ** 63 - 1)):
            with self.subTest(value=value):
                self.assertEqual(common.integer(value, "champ"), expected)

    def test_too_large_for_the_database(self) -> None:
        for value in (2 ** 63, -(2 ** 63), "9" * 40, "9" * 5000, "-" + "9" * 5000):
            with self.subTest(value=str(value)[:8]), self.assertRaisesRegex(ToolError, "^champ : entier trop grand"):
                common.integer(value, "champ")

    def test_bounds_and_wrong_types(self) -> None:
        with self.assertRaisesRegex(ToolError, "de 1 à 3"):
            common.integer(10 ** 30, "champ", 1, 3)
        for value in (True, 1.5, None, "abc", "²", "--4"):
            with self.subTest(value=value), self.assertRaisesRegex(ToolError, "entier attendu"):
                common.integer(value, "champ")
