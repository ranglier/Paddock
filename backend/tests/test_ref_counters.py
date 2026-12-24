"""Compteurs de déclenchements de skills lus dans une condition (activate_count_*) : lecture mécanique, sans déduction."""

from __future__ import annotations

import unittest

from paddock.ref import conditions


def read(*blocks: str) -> dict:
    return conditions.counter_requirements([(None, block) for block in blocks])


class CounterRequirementsTest(unittest.TestCase):
    def test_minimum_operators(self) -> None:
        self.assertEqual(read("activate_count_heal>=3&distance_rate>=50"),
                         {"needs": [("activate_count_heal", 3)], "in_all_cases": True, "unparsed": []})
        self.assertEqual(read("activate_count_middle>2")["needs"], [("activate_count_middle", 3)])

    def test_condition_without_counter(self) -> None:
        self.assertEqual(read("order==1&phase==2"), {"needs": [], "in_all_cases": False, "unparsed": []})
        self.assertEqual(read()["needs"], [])

    def test_other_operators_stay_raw(self) -> None:
        out = read("activate_count_heal==2&activate_count_start<=1&activate_count_heal>=0")
        self.assertEqual(out["needs"], [])
        self.assertEqual(out["unparsed"], ["activate_count_heal==2", "activate_count_start<=1",
                                           "activate_count_heal>=0"])

    def test_unreadable_and_unknown_terms_stay_raw(self) -> None:
        out = read("activate_count_heal>=2&terme illisible&is_activate_any_skill==1&order==1")
        self.assertEqual((out["needs"], out["unparsed"]),
                         ([("activate_count_heal", 2)], ["terme illisible", "is_activate_any_skill==1"]))

    def test_branch_or_block_without_counter(self) -> None:
        self.assertFalse(read("activate_count_heal>=3@order==1")["in_all_cases"])
        self.assertFalse(read("activate_count_heal>=3", "order==1")["in_all_cases"])
        both = read("activate_count_heal>=3@activate_count_heal>=2&activate_count_start>=1")
        self.assertEqual(both, {"needs": [("activate_count_heal", 3), ("activate_count_heal", 2),
                                          ("activate_count_start", 1)], "in_all_cases": True, "unparsed": []})

    def test_precondition_counts(self) -> None:
        out = conditions.counter_requirements([("activate_count_heal>=1", "order==1@order==2")])
        self.assertEqual((out["needs"], out["in_all_cases"]), ([("activate_count_heal", 1)], True))
