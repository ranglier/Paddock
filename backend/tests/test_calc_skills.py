"""Gain d'un skill de vitesse et effet d'une aptitude (formules du Reference Document)."""

from __future__ import annotations

import unittest

from paddock.calc import aptitude, speed


class SpeedSkillGainTest(unittest.TestCase):
    def test_document_examples(self) -> None:
        # Exemples de la section « Calculating Effectiveness of Skills » du Reference Document.
        self.assertAlmostEqual(speed.speed_skill_gain(0.35, 1.8, 2400)["value"], 1.512)
        self.assertAlmostEqual(speed.speed_skill_gain(0.25, 3, 2400)["value"], 1.8)
        self.assertAlmostEqual(speed.speed_skill_gain(0.35, 0.9, 1000)["value"], 0.315)

    def test_result_shape(self) -> None:
        result = speed.speed_skill_gain(0.35, 1.8, 2400)
        self.assertEqual(result["status"], "document")
        self.assertEqual(result["source"]["section"], "Calculating Effectiveness of Skills")
        self.assertAlmostEqual(result["detail"]["effective_duration_s"], 4.32)
        self.assertIn("1000", result["formula"])
        self.assertTrue(result["limits"])

    def test_invalid(self) -> None:
        for args in ((-0.1, 1, 2000), (0.3, 0, 2000), (0.3, 1, "x"), (0.3, 1, float("nan"))):
            with self.assertRaises(ValueError):
                speed.speed_skill_gain(*args)


class AptitudeEffectTest(unittest.TestCase):
    def test_s_ranks(self) -> None:
        self.assertEqual(aptitude.aptitude_effect("distance", "S")["value"], 5)
        self.assertEqual(aptitude.aptitude_effect("surface", "S")["value"], 5)
        self.assertEqual(aptitude.aptitude_effect("style", "S")["value"], 10)

    def test_affected_quantity_and_multiplier(self) -> None:
        result = aptitude.aptitude_effect("surface", "b")
        self.assertEqual(result["value"], -10)
        self.assertEqual(result["detail"]["affects"], "accélération")
        self.assertAlmostEqual(result["detail"]["multiplier"], 0.9)
        self.assertEqual(aptitude.aptitude_effect("style", "A")["detail"]["affects"], "Wit")
        self.assertEqual(aptitude.aptitude_effect("distance", "G")["value"], -90)
        self.assertEqual(result["status"], "document")
        self.assertEqual(result["source"]["section"], "Aptitudes")

    def test_invalid(self) -> None:
        with self.assertRaises(ValueError):
            aptitude.aptitude_effect("weather", "S")
        with self.assertRaises(ValueError):
            aptitude.aptitude_effect("style", "SS")
